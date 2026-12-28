"""Financeiro pela API.

    /finance/accounts/{id}/statement/?date_from=&date_to=   extrato com saldo corrido
    POST /finance/accounts/transfer/      {source, target, amount, description}
    /finance/titles/, /finance/installments/{id}/settle/    contas a pagar/receber e baixa
    /finance/transactions/                lançamento avulso (despesa/receita sem título)
    POST /finance/transactions/{id}/reverse/                estorno (lançamento não se edita)
    /finance/recurring/ (+ POST {id}/generate/, POST generate-all/)  contas recorrentes
    GET /finance/installments/{id}/credit/  crédito disponível do cliente/fornecedor da parcela
    Relatórios: /reports/dre/, /reports/cash-flow/, /reports/balances/, /reports/aging/
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from starrp.core.bulk import bulk_action
from starrp.core.errors import BusinessError, StateConflict
from starrp.core.text import decimals_as_text
from starrp.core.viewsets import TenantViewSet
from starrp.models import (
    FinancialAccount, FinancialCategory, FinancialTitle, FinancialTransaction, Installment, InstallmentCharge,
    RecurringTitle, TitleAttachment, TitleStatus, UserProfile,
)
from starrp.models.platform import Module
from starrp.serializers import finance as s
from starrp.services import attachments, cash_flow, charges, customer_messages, dre, finance, ledger, recurring


class FinanceView:
    required_module = Module.FINANCE
    permission_code = "finance"

    def check_account(self, account):
        """Quem é de algumas filiais não TIRA dinheiro da conta da rede (R4-10): o lançamento direto já era
        recusado, mas transferência, baixa e estorno passavam."""
        check_network_account(self.request, account)


def check_network_account(request, account):
    if account is not None and account.store_id is None and getattr(request, "allowed_store_ids", None) is not None:
        raise PermissionDenied("Esta conta é da rede; só quem acessa todas as filiais movimenta o dinheiro dela.")


class FinancialAccountViewSet(FinanceView, TenantViewSet):
    model = FinancialAccount
    serializer_class = s.FinancialAccountSerializer
    filterset_fields = ["kind", "is_active", "store"]
    search_fields = ["name", "bank_code", "agency"]

    def perform_destroy(self, instance):
        if instance.payment_methods.filter(deleted_at__isnull=True).exists():
            raise StateConflict("Esta conta recebe uma forma de pagamento: troque a conta dela antes de excluir.")
        if instance.opening_balance + cash_flow._net(instance.transactions.filter(deleted_at__isnull=True)):
            raise StateConflict("Esta conta tem saldo: transfira o dinheiro antes de excluir.")
        super().perform_destroy(instance)

    @action(detail=True, methods=["get"])
    def statement(self, request, pk=None):
        return Response(decimals_as_text(cash_flow.statement(self.get_object(), request.query_params)))

    @action(detail=False, methods=["post"])
    def transfer(self, request):
        source = get_object_or_404(FinancialAccount.objects, pk=request.data.get("source"))
        self.check_account(source)
        target = get_object_or_404(FinancialAccount.objects, pk=request.data.get("target"))
        try:
            amount = Decimal(str(request.data.get("amount") or "0"))
        except InvalidOperation:
            raise BusinessError("Informe um valor válido.") from None
        if not amount.is_finite() or amount > Decimal("1e12"):
            raise BusinessError("Informe um valor válido.")
        amount = amount.quantize(Decimal("0.01"))
        if amount <= 0:
            raise BusinessError("Informe um valor maior que zero.")
        day = parse_date(str(request.data.get("date") or "")) or None
        ledger.transfer(source, target, amount, description=str(request.data.get("description", "")),
                        user=request.user, date=day)
        return Response(decimals_as_text(cash_flow.balances(request.account, request.store)), status=201)


class FinancialCategoryViewSet(FinanceView, TenantViewSet):
    model = FinancialCategory
    serializer_class = s.FinancialCategorySerializer
    tree_parent = "parent"
    filterset_fields = ["kind", "parent", "is_active"]
    search_fields = ["name"]  # "marketing" → a categoria (a Cosmos e o seletor procuram pelo nome)

    def perform_destroy(self, instance):
        if instance.system_key:
            raise StateConflict("Categoria usada nos lançamentos automáticos: renomeie, mas não exclua.")
        super().perform_destroy(instance)


class FinancialTitleViewSet(FinanceView, TenantViewSet):
    model = FinancialTitle
    serializer_class = s.FinancialTitleSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]
    select_related = ("customer", "supplier", "category")
    prefetch_related = ("installments__charges__integration", "installments__charges__attachments", "tags")
    filterset_fields = {"kind": ["exact"], "status": ["exact"], "customer": ["exact"], "supplier": ["exact"],
                        "issue_date": ["gte", "lte"]}
    search_fields = ["description", "document_number", "customer__name", "supplier__name"]

    def get_queryset(self):
        """`?boleto=missing`: contas a receber com parcela em aberto sem boleto; `?boleto=generated`: todas com boleto.
        `?in_revenue=1`: só as que a DRE conta como receita (o link do relatório abre a lista com elas)."""
        qs = super().get_queryset()
        if self.request.query_params.get("in_revenue") == "1":
            qs = dre.revenue_titles(qs)
        wanted = self.request.query_params.get("boleto")
        if wanted not in ("missing", "generated"):
            return qs
        live = InstallmentCharge.all_objects.filter(installment=OuterRef("pk"), deleted_at__isnull=True,
                                                    status__in=charges.LIVE)
        bare = (Installment.all_objects.filter(title=OuterRef("pk"), deleted_at__isnull=True, status__in=charges.OPEN)
                .annotate(has_live=Exists(live)).filter(has_live=False))
        any_open = Installment.all_objects.filter(title=OuterRef("pk"), deleted_at__isnull=True, status__in=charges.OPEN)
        qs = qs.filter(kind=FinancialTitle.Kind.RECEIVABLE).exclude(status=TitleStatus.CANCELLED)
        if wanted == "missing":
            return qs.filter(Exists(bare))
        return qs.filter(Exists(any_open)).exclude(Exists(bare))

    def list(self, request, *args, **kwargs):
        from starrp.services.report_closing import ensure_recurring

        ensure_recurring(request.account)  # sem Celery, as recorrências do dia nascem aqui
        return super().list(request, *args, **kwargs)

    # Pedir a exclusão é de quem cancela; AUTORIZAR (usuário e senha) é de quem tem `finance.delete`.
    action_permissions = {"replan": "finance.update", "remove": "finance.manage", "activity": "finance.view",
                          "attach": "finance.update", "attachment_file": "finance.view",
                          "remove_attachment": "finance.update", "organize": "finance.update",
                          "assignees": "finance.view", "charge_all": "finance.update"}

    @action(detail=True, methods=["post"], url_path="charge-all")
    def charge_all(self, request, pk=None):
        """Gera os boletos de todas as parcelas em aberto que ainda não têm: {"integration"?}."""
        title = self.get_object()
        self.check_writable(title)
        return Response(charges.create_all(title, request.user, request.data.get("integration") or None))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Cancela um título lançado à mão que não tem baixa."""
        return Response(self.get_serializer(finance.cancel_title(self.get_object(), request.user)).data)

    @action(detail=True, methods=["post"])
    def replan(self, request, pk=None):
        """Edita as parcelas sem baixa: {"installments": [{"id"?, "due_date", "amount", "discount"}]}."""
        title = self.get_object()
        self.check_writable(title)
        body = s.PlanSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        plan = [dict(row) for row in body.validated_data["installments"]]
        finance.replan_installments(title, plan, request.user)
        return Response(self.get_serializer(self.get_queryset().get(pk=title.pk)).data)

    # --- painel: anexos, responsável, tags e linha do tempo ------------------------------------------
    @action(detail=True, methods=["get"])
    def activity(self, request, pk=None):
        """Linha do tempo do painel (pagamentos com comprovantes, cobranças, anexos), responsável e tags."""
        return Response(attachments.activity(self.get_object()))

    @action(detail=True, methods=["post"], url_path="attachments")
    def attach(self, request, pk=None):
        """Anexa um arquivo (multipart): file, kind?, note?, installment? OU settlement? (pagamento)."""
        title = self.get_object()
        self.check_writable(title)
        row = attachments.add(title, request.FILES.get("file"), request.user,
                              installment=request.data.get("installment") or None,
                              settlement=request.data.get("settlement") or None,
                              kind=request.data.get("kind") or TitleAttachment.Kind.OTHER, note=request.data.get("note", ""))
        return Response(attachments.serialize(row), status=201)

    def _attachment(self, title, att):
        return get_object_or_404(TitleAttachment.all_objects.select_related("installment", "title"), pk=att, title=title,
                                 deleted_at__isnull=True)

    @action(detail=True, methods=["get"], url_path=r"attachments/(?P<att>[0-9a-f-]{36})")
    def attachment_file(self, request, pk=None, att=None):
        """O arquivo do anexo, só pela API (pasta privada). PDF/imagem abrem no navegador; o resto baixa."""
        row = self._attachment(self.get_object(), att)
        inline = attachments.extension(row.name) in attachments.INLINE and request.query_params.get("download") != "1"
        response = FileResponse(row.file.open("rb"), as_attachment=not inline, filename=row.name,
                                content_type=row.content_type or "application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response

    @action(detail=True, methods=["post"], url_path=r"attachments/(?P<att>[0-9a-f-]{36})/remove")
    def remove_attachment(self, request, pk=None, att=None):
        title = self.get_object()
        self.check_writable(title)
        attachments.remove(self._attachment(title, att), request.user)
        return Response(status=204)

    @action(detail=True, methods=["post"])
    def organize(self, request, pk=None):
        """Responsável e tags, salvos na hora: {"assignee"?: id|null, "tags"?: [nomes]}."""
        title = self.get_object()
        self.check_writable(title)
        attachments.organize(title, request.user, tags=request.data.get("tags"), assignee=request.data.get("assignee"),
                             set_assignee="assignee" in request.data)
        return Response(attachments.activity(self.get_queryset().get(pk=title.pk)))

    @action(detail=False, methods=["get"], url_path="assignees")
    def assignees(self, request):
        """Quem pode ser responsável: os usuários ativos da conta (nome e id, nada mais)."""
        users = (get_user_model().objects.filter(
            is_active=True, pk__in=UserProfile.all_objects.filter(account=request.account, deleted_at__isnull=True)
            .values("user_id")).order_by("first_name", "username"))
        return Response([{"id": str(u.pk), "name": u.get_full_name() or u.username} for u in users])

    @action(detail=True, methods=["post"])
    def remove(self, request, pk=None):
        """Exclui um título JÁ cancelado: {"reason", "approval": {"username", "password"}}."""
        title = self.get_object()
        self.check_writable(title)
        finance.delete_cancelled_title(title, request.user, request.data.get("approval"), request.data.get("reason"))
        return Response(status=204)


class InstallmentViewSet(FinanceView, TenantViewSet):
    model = Installment
    serializer_class = s.InstallmentSerializer
    http_method_names = ["get", "post", "head", "options"]
    select_related = ("title__customer", "title__supplier")
    prefetch_related = ("charges__integration", "charges__attachments")
    action_permissions = {"charge": "finance.update", "cancel_charge": "finance.update", "charge_document": "finance.update",
                          "recharge": "finance.update",
                          "charge_options": "finance.view"}
    filterset_fields = {"title": ["exact"], "status": ["exact"], "due_date": ["gte", "lte"],
                        "title__kind": ["exact"], "title__customer": ["exact"], "title__supplier": ["exact"]}

    @action(detail=True, methods=["post"])
    def settle(self, request, pk=None):
        body = s.SettleSerializer(data=request.data, context=self.get_serializer_context())
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        installment = self.get_object()
        if installment.title.kind == FinancialTitle.Kind.PAYABLE:
            self.check_account(data.get("financial_account"))
        part = finance.settle(installment, data.pop("financial_account", None), data.pop("amount"), request.user,
                              **data)
        return Response(self.get_serializer(part).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def unsettle(self, request, pk=None):
        """Desfaz a baixa lançada por engano: {"reason"}."""
        installment = self.get_object()
        for tx in installment.transactions.filter(reversal_of__isnull=True).select_related("financial_account"):
            self.check_account(tx.financial_account)
        part = finance.unsettle(installment, request.user, request.data.get("reason"))
        return Response(self.get_serializer(part).data)

    @action(detail=False, methods=["get"], url_path="charge-options")
    def charge_options(self, request):
        """Integrações que geram cobrança (Stripe...): o botão "Gerar cobrança" só aparece se houver alguma."""
        return Response(charges.options(request.account))

    @action(detail=True, methods=["post"])
    def charge(self, request, pk=None):
        """Gera a cobrança da parcela a receber: {"integration"?}. Valor = saldo da parcela."""
        installment = self.get_object()
        self.check_writable(installment.title)
        charges.create(installment, request.user, request.data.get("integration") or None)
        return Response(self.get_serializer(self.get_queryset().get(pk=installment.pk)).data)

    @action(detail=True, methods=["post"], url_path="cancel-charge")
    def cancel_charge(self, request, pk=None):
        """Cancela no serviço a cobrança aguardando pagamento: {"charge"}."""
        installment = self.get_object()
        self.check_writable(installment.title)
        charge = get_object_or_404(InstallmentCharge.all_objects, pk=request.data.get("charge"),
                                   installment=installment, deleted_at__isnull=True)
        charges.cancel(charge, request.user)
        return Response(self.get_serializer(self.get_queryset().get(pk=installment.pk)).data)

    @action(detail=True, methods=["post"])
    def recharge(self, request, pk=None):
        """Refazer o boleto: exclui o aguardando pagamento (e o PDF dele) e gera outro na mesma integração."""
        installment = self.get_object()
        self.check_writable(installment.title)
        charges.redo(installment, request.user)
        return Response(self.get_serializer(self.get_queryset().get(pk=installment.pk)).data)

    @action(detail=False, methods=["get"], url_path="message-options")
    def message_options(self, request):
        """Integrações que mandam mensagem ao cliente (E-mail SMTP, StarChats): vazio, o botão não aparece."""
        return Response(customer_messages.options(request.account))

    @action(detail=True, methods=["post"])
    def notify(self, request, pk=None):
        """"Enviar ao cliente": a cobrança (ou o aviso de atraso) agora, por e-mail/WhatsApp: {"integration"?}."""
        installment = self.get_object()
        self.check_writable(installment.title)
        rows = customer_messages.send_manual(installment, request.user, request.data.get("integration") or None)
        return Response([{"integration": str(r.integration_id or "system"), "channel": r.channel, "status": r.status, "to": r.to,
                          "error": r.error} for r in rows if r is not None])

    @action(detail=True, methods=["post"], url_path="charge-document")
    def charge_document(self, request, pk=None):
        """Anexa (de novo) o PDF do boleto/fatura da cobrança ao título: {"charge"}."""
        installment = self.get_object()
        self.check_writable(installment.title)
        charge = get_object_or_404(InstallmentCharge.all_objects, pk=request.data.get("charge"),
                                   installment=installment, deleted_at__isnull=True)
        charges.attach_document(charge, request.user)
        return Response(self.get_serializer(self.get_queryset().get(pk=installment.pk)).data)

    @action(detail=True, methods=["get"])
    def credit(self, request, pk=None):
        title = self.get_object().title
        party = finance._party(title)
        value = finance.party_credit(**party) if party else Decimal("0")
        return Response({"credit": str(max(value, Decimal("0")).quantize(Decimal("0.01"))),
                         "party": (title.customer or title.supplier).name if party else None})


class FinancialTransactionViewSet(FinanceView, TenantViewSet):
    """Lançamento é imutável: errado se corrige com estorno, para o extrato contar a história."""

    model = FinancialTransaction
    serializer_class = s.FinancialTransactionSerializer
    http_method_names = ["get", "post", "head", "options"]
    select_related = ("financial_account", "category", "customer", "supplier")
    filterset_fields = {"financial_account": ["exact"], "kind": ["exact"], "date": ["gte", "lte"],
                        "category": ["exact"], "reconciled": ["exact"], "sale": ["exact"], "cash_session": ["exact"],
                        "customer": ["exact"], "supplier": ["exact"]}
    search_fields = ["description"]

    def get_queryset(self):
        """`?in_revenue=1`: só as entradas avulsas que a DRE conta como receita (o link do relatório)."""
        qs = super().get_queryset()
        if self.request.query_params.get("in_revenue") == "1":
            qs = dre.revenue_direct(dre.direct_entries(qs.filter(kind=FinancialTransaction.Kind.IN)))
        return qs

    def save_kwargs(self, serializer, creating):
        return {**super().save_kwargs(serializer, creating), "operator": self.request.user}

    @bulk_action("Estornar", icon="pi pi-undo", danger=True, permission="manage",
                 confirm="Estornar os lançamentos selecionados? Cada um ganha um lançamento inverso.")
    def bulk_reverse(self, request, queryset, params):
        done, skipped = 0, []
        for tx in queryset:
            reason = ("já é um estorno" if tx.reversal_of_id else "baixa de parcela: estorne pelo título"
                      if tx.installment_id else "já estornado" if tx.reversals.exists()
                      else "conta da rede" if self._restricted() and any(
                          leg.financial_account.store_id is None for leg in ledger.legs(tx)) else "")
            if reason:
                skipped.append({"id": str(tx.pk), "label": tx.description, "reason": reason})
                continue
            try:
                with transaction.atomic():
                    ledger.reverse(tx, description=str(params.get("reason") or ""), user=request.user)
            except BusinessError as error:
                skipped.append({"id": str(tx.pk), "label": tx.description, "reason": str(error.detail)})
                continue
            done += 1
        return {"affected": done, "skipped": skipped}

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reverse(self, request, pk=None):
        tx = self.get_object()
        if tx.reversal_of_id:
            raise StateConflict("Este lançamento já é um estorno.")
        if tx.installment_id:
            raise StateConflict("Baixa de parcela se desfaz na parcela (Desfazer baixa).")
        for leg in ledger.legs(tx):  # transferência: estornar uma perna desfaz as duas
            self.check_account(leg.financial_account)
        reversal = ledger.reverse(tx, description=str(request.data.get("reason") or ""), user=request.user)
        return Response(self.get_serializer(reversal).data, status=201)


class RecurringTitleViewSet(FinanceView, TenantViewSet):
    """Conta recorrente: gera um título por mês (tarefa diária ou "Gerar agora")."""

    model = RecurringTitle
    serializer_class = s.RecurringTitleSerializer
    select_related = ("customer", "supplier", "category")
    filterset_fields = ["kind", "is_active", "customer", "supplier", "category"]
    search_fields = ["description", "customer__name", "supplier__name"]

    def get_queryset(self):
        # `generated` do serializer na mesma query (antes: uma contagem por recorrência).
        return super().get_queryset().annotate(
            generated_count=Count("titles", filter=Q(titles__deleted_at__isnull=True), distinct=True))

    @action(detail=True, methods=["post"])
    def generate(self, request, pk=None):
        rec = self.get_object()
        created = recurring.generate_one(rec, user=request.user, catch_up=True)
        rec.refresh_from_db()
        upcoming = recurring.upcoming(rec, 1) if rec.is_active else []
        # O próximo que ainda vai nascer: a tela diz quando, em vez de "gerado" sem ter gerado nada.
        return Response({"created": len(created), "titles": [str(t.pk) for t in created],
                         "next_due": upcoming[0].isoformat() if upcoming else None,
                         "next_generation": (upcoming[0] - timedelta(days=rec.lead_days)).isoformat() if upcoming else None})

    @action(detail=False, methods=["post"], url_path="generate-all")
    def generate_all(self, request):
        return Response({"created": recurring.generate_all(request.account)})
