"""Fiscal de saída: perfil tributário, configuração da loja, numeração e notas.

Mudanças em relação ao StarChef:
- `FiscalConfig` são os "Dados fiscais" do emitente (CNPJ, IE, regime, endereço,
  certificado), cadastro próprio da conta: uma ou mais lojas apontam para ele
  (`Store.fiscal_config`). O mesmo CNPJ serve a emissão e a busca de notas de
  entrada na SEFAZ (DF-e);
- numeração em `FiscalSeries` (uma linha por modelo + série + origem), no lugar
  de `series`/`next_number`/`cloud_series`/`cloud_next_number` soltos — a loja
  emite NFC-e no PDV e NF-e para empresa, e a nuvem usa série própria;
- `certificate_ref` e `provider_token` saíram (duplicavam arquivo e tokens);
- `Invoice` aponta para a venda por FK: uma nota rejeitada/cancelada pode ser
  reemitida, o que o OneToOne antigo impedia.
"""
from django.core.exceptions import ValidationError
import uuid

from django.db import models

from starrp.core.secrets import EncryptedTextField, decrypt_bytes, private_storage
from starrp.models.base import PercentField, TenantModel, alive
from starrp.models.company import AddressFields


class DocumentModel(models.TextChoices):
    NFCE = "65", "NFC-e (modelo 65)"
    NFE = "55", "NF-e (modelo 55)"


class Environment(models.TextChoices):
    PRODUCTION = "1", "Produção"
    HOMOLOGATION = "2", "Homologação"


class FiscalProfile(TenantModel):
    """Regra de tributação reutilizável. NCM e CEST aqui valem para os produtos do perfil que não têm
    os próprios (`Product.fiscal_ncm`). A conta cria os seus; os pré-prontos (`is_system`,
    `services/system_data.FISCAL_PROFILES`) não são excluídos."""

    name = models.CharField(max_length=120)
    is_system = models.BooleanField(default=False, help_text="Pré-pronto do sistema: ajusta, mas não exclui.")
    ncm = models.CharField(max_length=8, blank=True, help_text="Vale para o produto do perfil que não tiver NCM próprio.")
    cest = models.CharField(max_length=7, blank=True, help_text="Vale para o produto do perfil que não tiver CEST próprio.")
    cfop = models.CharField(max_length=4, default="5102")
    cfop_interstate = models.CharField(max_length=4, blank=True, help_text="CFOP para outra UF (ex.: 6102).")
    csosn = models.CharField(max_length=3, blank=True, help_text="Simples Nacional (ex.: 102).")
    cst_icms = models.CharField(max_length=2, blank=True, help_text="Regime normal.")
    icms_rate = PercentField()
    pis_cst = models.CharField(max_length=2, default="49")
    pis_rate = PercentField()
    cofins_cst = models.CharField(max_length=2, default="49")
    cofins_rate = PercentField()
    approx_tax_rate = PercentField(help_text="Tributos aproximados (Lei 12.741) em %.")
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["account", "name"], condition=alive(), name="uniq_fiscal_profile"),
        ]

    def __str__(self):
        return self.name


def certificate_path(_instance, _filename):
    """Nome aleatório: nada de CNPJ no caminho (o CNPJ é público e o arquivo não pode ser adivinhado)."""
    return f"certificates/{uuid.uuid4().hex}.pfx.enc"


class FiscalConfig(AddressFields, TenantModel):
    """Dados fiscais de um emitente (um CNPJ). As lojas se vinculam a ele."""

    class Provider(models.TextChoices):
        MANUAL = "manual", "Manual (sem transmissão)"
        FOCUS_NFE = "focus_nfe", "Focus NFe"
        ACBRLIB = "acbrlib", "ACBrLib (comunicador próprio)"

    class Crt(models.TextChoices):
        SIMPLES = "1", "Simples Nacional"
        SIMPLES_EXCESS = "2", "Simples Nacional - excesso de sublimite"
        NORMAL = "3", "Regime Normal"
        MEI = "4", "Simples Nacional - MEI"

    class ProviderSync(models.TextChoices):
        NOT_CONFIGURED = "not_configured", "Não configurado"
        PENDING = "pending", "Aguardando"
        SYNCED = "synced", "Sincronizado"
        ERROR = "error", "Erro"

    name = models.CharField(max_length=120, help_text="Como aparece nas listas (ex.: Matriz).")
    legal_name = models.CharField(max_length=180, help_text="Razão social.")
    trade_name = models.CharField(max_length=160, blank=True, help_text="Nome fantasia.")
    cnpj = models.CharField(max_length=18)
    state_registration = models.CharField(max_length=20, blank=True, help_text="Inscrição estadual (IE).")
    municipal_registration = models.CharField(max_length=20, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)

    provider = models.CharField(max_length=20, choices=Provider.choices, default=Provider.MANUAL)
    environment = models.CharField(max_length=1, choices=Environment.choices, default=Environment.HOMOLOGATION)
    crt = models.CharField(max_length=1, choices=Crt.choices, default=Crt.SIMPLES)
    default_profile = models.ForeignKey(
        FiscalProfile, null=True, blank=True, related_name="+", on_delete=models.SET_NULL
    )
    strict_fiscal_profile = models.BooleanField(default=False, help_text="Recusa item com perfil incompleto.")
    # MEI (CRT 4), a partir de 1º/01/2027 (Resolução CGSN 195/2026, facultativo): a DASN-Simei pode servir de documento
    # fiscal na venda a consumidor pessoa física sem CNPJ. Ligado, o PDV não emite SOZINHO nesses casos; emite se o
    # cliente pedir (pelo pedido) e sempre para CNPJ. Ver shared/fiscal/document.ts (`autoEmitSkip`).
    mei_consumer_without_invoice = models.BooleanField(
        "MEI: sem nota automática para pessoa física", default=False,
        help_text="Só para MEI, a partir de 2027: venda a consumidor sem CNPJ não emite nota sozinha (DASN-Simei). "
                  "Para CNPJ, ou se o cliente pedir, a nota sai.")
    # Contingência offline da NFC-e (tpEmis=9). Documento emitido não se apaga.
    offline_contingency = models.BooleanField(default=False)
    # Emissão no próprio terminal (PDV desktop/web pelo Comunicador Fiscal): faz parte do Base.
    local_fiscal_enabled = models.BooleanField(default=False)
    local_fiscal_contingency = models.BooleanField(default=False)
    local_fiscal_url = models.CharField(max_length=255, blank=True)

    csc_id = models.CharField(max_length=6, blank=True)
    # Segredos cifrados no banco (core/secrets.py) e fora do histórico.
    csc_token = EncryptedTextField(blank=True)
    qr_base_url = models.URLField(blank=True)
    portal_url = models.URLField(blank=True)
    # Certificado A1: pasta PRIVADA (nunca servida por /media), nome aleatório e conteúdo cifrado.
    # Ler sempre por `certificate_bytes()`.
    certificate_file = models.FileField(upload_to=certificate_path, storage=private_storage, null=True, blank=True)
    certificate_password = EncryptedTextField(blank=True)
    certificate_valid_until = models.DateTimeField(null=True, blank=True)
    certificate_cnpj = models.CharField(max_length=18, blank=True)
    certificate_name = models.CharField(max_length=255, blank=True)

    # Provedor externo (Focus NFe): cadastro da empresa lá e seus tokens.
    provider_company_id = models.CharField(max_length=80, blank=True)
    provider_token_production = EncryptedTextField(blank=True)
    provider_token_homologation = EncryptedTextField(blank=True)
    provider_sync_status = models.CharField(
        max_length=20, choices=ProviderSync.choices, default=ProviderSync.NOT_CONFIGURED
    )
    provider_sync_error = models.TextField(blank=True)
    provider_synced_at = models.DateTimeField(null=True, blank=True)
    provider_data = models.JSONField(default=dict, blank=True)

    # Notas de entrada (DF-e): o que a SEFAZ tem emitido contra este CNPJ.
    dfe_enabled = models.BooleanField(default=True, help_text="Busca na SEFAZ as notas emitidas para este CNPJ.")
    dfe_auto_science = models.BooleanField(
        default=True, help_text="Dá ciência da operação sozinho para baixar o XML com os itens.")
    dfe_auto_entry = models.BooleanField(
        default=True, help_text="Nota com todos os itens vinculados já vira entrada de estoque (rascunho).")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["account", "cnpj"], condition=alive(), name="uniq_fiscal_config_cnpj"),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        errors = {}
        if self.local_fiscal_contingency and not self.local_fiscal_enabled:
            errors["local_fiscal_contingency"] = "Contingência local exige a emissão local ligada."
        if self.local_fiscal_enabled and self.provider == self.Provider.MANUAL:
            errors["local_fiscal_enabled"] = "O provedor Manual não transmite nada."
        if errors:
            raise ValidationError(errors)

    @property
    def is_ready(self):
        if self.provider == self.Provider.FOCUS_NFE:
            token = (
                self.provider_token_production
                if self.environment == Environment.PRODUCTION
                else self.provider_token_homologation
            )
            return bool(self.cnpj and self.state and token)
        return bool(self.cnpj and self.state and self.csc_token and self.certificate_file)

    def certificate_bytes(self) -> bytes:
        """O .pfx em claro (o arquivo fica cifrado na pasta privada)."""
        with self.certificate_file.open("rb") as handle:
            return decrypt_bytes(handle.read())


class FiscalSeries(TenantModel):
    """Um contador de numeração. Loja e nuvem nunca dividem série: offline,
    as duas repetiriam número na SEFAZ."""

    class Origin(models.TextChoices):
        STORE = "store", "Loja / terminal"
        CLOUD = "cloud", "Nuvem"

    config = models.ForeignKey(FiscalConfig, related_name="series", on_delete=models.CASCADE)
    document_model = models.CharField(max_length=2, choices=DocumentModel.choices, default=DocumentModel.NFCE)
    series = models.PositiveIntegerField(default=1)
    origin = models.CharField(max_length=5, choices=Origin.choices, default=Origin.STORE)
    # Série própria do PDV desktop que emite pelo comunicador local: offline, cada caixa numera
    # a sua e dois caixas nunca repetem número (`services/fiscal_emission.py`).
    terminal = models.ForeignKey("starrp.Terminal", null=True, blank=True, related_name="fiscal_series",
                                 on_delete=models.SET_NULL)
    next_number = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["config", "document_model", "series"], condition=alive(), name="uniq_fiscal_series"
            ),
        ]

    def __str__(self):
        return f"{self.get_document_model_display()} série {self.series} ({self.origin})"
