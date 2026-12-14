"""Recrutamento ("Trabalhe conosco"): o formulário montado na tela e o envio pelo link público, sem login.

FORMULÁRIO: nome, CPF, e-mail e telefone o candidato sempre informa. O resto são as perguntas que o RH monta
(`questions`):
    {"id": "experiencia", "type": "long_text", "label": "Conte sua experiência", "help": "", "required": true}
Tipos: texto curto, texto longo, e-mail, telefone, número, data, escolha única (`select`), várias escolhas
(`checkboxes`, com `options`) e arquivo (`file`, com `accept`: as extensões aceitas, só as de `SAFE_TYPES`).

Na mesma lista entram BLOCOS DE CONTEÚDO, que só se leem (não têm resposta): título (`heading`, em `label`),
parágrafo (`paragraph`, em `text`), a descrição da vaga (`description`: o texto "Sobre a vaga" naquele ponto),
aviso (`notice`, `text` + `tone`) e imagem (`image`: o id de uma `Image` DA CONTA + `size`, mostrada como fundo de um
bloco; a URL é montada aqui na leitura, nunca vem do cliente).

ARQUIVOS — só documento e imagem, nada que execute ou carregue macro:
- extensão da lista segura (PDF, Word, LibreOffice, RTF, texto, JPG, PNG) E dentro do que a pergunta aceita;
- o conteúdo precisa ser mesmo do tipo (assinatura do arquivo): um .exe renomeado para .pdf é recusado;
- Word/LibreOffice com macro é recusado (.docx com vbaProject, .doc com VBA, .odt com Basic/Scripts), assim como RTF
  com objeto embutido e PDF com JavaScript, ação de abrir programa ou arquivo embutido;
- até 5 MB por arquivo; nome original só no banco, o arquivo vai para a pasta PRIVADA com nome aleatório e só sai pela
  API (download, sem executar no navegador). Viram documentos da candidatura (aba Documentos).
Não é um antivírus: é recusar tudo que não for um documento comum e nunca servir o arquivo como página.

ENVIO: limite por IP (throttle `careers`), campo-isca contra robô, uma candidatura por CPF em cada formulário (para
sempre: a constraint `uniq_application_form_cpf` garante mesmo com dois envios ao mesmo tempo) e uma por e-mail a cada
24 horas. Quem acompanha o formulário (aba Compartilhamento) e quem tem `hr.view` são avisados.
"""
import io
import re
import secrets
import zipfile
from datetime import date, timedelta
from pathlib import Path

from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from starrp.core.documents import is_valid_cpf
from starrp.core.errors import BusinessError
from starrp.models import Account, Image, JobApplication, RecordAttachment, RecordFollower, RecruitmentForm
from starrp.models.platform import Module
from starrp.services import notifications

FIELD_TYPES = {"short_text": "Texto curto", "long_text": "Texto longo", "email": "E-mail", "phone": "Telefone",
               "number": "Número", "date": "Data", "select": "Escolha única", "checkboxes": "Várias escolhas",
               "file": "Arquivo"}
#: Blocos de conteúdo: só texto/imagem para ler, sem resposta.
BLOCK_TYPES = {"heading": "Título", "paragraph": "Parágrafo", "description": "Descrição da vaga", "notice": "Aviso",
               "image": "Imagem"}
NOTICE_TONES = ("info", "success", "warning", "danger")
IMAGE_SIZES = ("sm", "md", "lg")
MAX_BLOCKS = 30
MAX_PARAGRAPH = 3000
MAX_NOTICE = 500
MAX_FIELDS = 40
MAX_FILE_FIELDS = 5
MAX_OPTIONS = 30
MAX_TEXT = {"short_text": 300, "long_text": 5000, "email": 254, "phone": 32, "number": 30, "date": 10}
TYPED = ("short_text", "long_text", "email", "phone", "number")  # perguntas digitadas: têm texto de exemplo
MAX_FILE_SIZE = 5 * 1024 * 1024
# Todos os arquivos juntos: o nginx de produção recusa envio acima de 10 MB (sem explicar); aqui a mensagem é clara.
MAX_TOTAL_SIZE = 9 * 1024 * 1024
DEDUP_HOURS = 24

#: Extensão → tipo servido. SÓ documento e imagem comuns (nada de executável, script, HTML, SVG, planilha com macro).
SAFE_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".rtf": "application/rtf",
    ".txt": "text/plain",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}
DEFAULT_ACCEPT = [".pdf", ".doc", ".docx", ".odt"]
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# PDF: o que executa algo ao abrir (JavaScript, abrir programa, arquivo dentro do PDF, mídia/Flash).
PDF_DANGER = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFiles?|RichMedia)\b")
# .doc (OLE): as pastas de macro aparecem pelo nome, em UTF-16.
OLE_MACRO_NAMES = [name.encode("utf-16-le") for name in ("Macros", "_VBA_PROJECT", "VBA")]
ZIP_MAX_ENTRIES = 2000
ZIP_MAX_UNPACKED = 60 * 1024 * 1024


def _clean(value, size):
    return " ".join(str(value or "").split())[:size]


def _clean_text(value, size):
    """Texto com parágrafos: mantém as quebras de linha (no máximo uma linha em branco seguida)."""
    lines = [" ".join(line.split()) for line in str(value or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:size]


def is_block(item):
    return isinstance(item, dict) and item.get("type") in BLOCK_TYPES


# ── Formulário (o que o RH monta) ──────────────────────────────────────────────────────────────────────────────


def new_token():
    return secrets.token_urlsafe(24)


def _clean_block(item, kind, index, account):
    """Bloco de conteúdo (sem resposta). `index` = posição na lista inteira, como a tela conta."""
    row = {"type": kind}
    if kind == "heading":
        row["label"] = _clean(item.get("label"), 200)
        if not row["label"]:
            raise BusinessError(f"Bloco {index}: escreva o título.", code="form_fields")
    elif kind in ("paragraph", "notice"):
        row["text"] = _clean_text(item.get("text"), MAX_PARAGRAPH if kind == "paragraph" else MAX_NOTICE)
        if not row["text"]:
            raise BusinessError(f"Bloco {index}: escreva o texto.", code="form_fields")
        if kind == "notice":
            row["tone"] = item.get("tone") if item.get("tone") in NOTICE_TONES else "info"
    elif kind == "image":
        image_id = str(item.get("image") or "")
        found = Image.all_objects.filter(pk=image_id, deleted_at__isnull=True,
                                         **({"account": account} if account else {})).exists() \
            if re.fullmatch(r"[0-9a-fA-F-]{32,36}", image_id) else False
        if not found:
            raise BusinessError(f"Bloco {index}: envie a imagem.", code="form_fields")
        row["image"] = image_id.lower()
        row["size"] = item.get("size") if item.get("size") in IMAGE_SIZES else "md"
        row["label"] = _clean(item.get("label"), 120)  # texto por cima da imagem (opcional)
    return row


def clean_questions(raw, account=None):
    """Confere e normaliza as perguntas e os blocos montados na tela. Item sem id ganha um.

    `account`: a imagem de um bloco precisa ser desta conta (sem ela, qualquer imagem existente passaria)."""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise BusinessError("Perguntas inválidas.", code="form_fields")
    blocks = sum(1 for item in raw if is_block(item))
    if len(raw) - blocks > MAX_FIELDS:
        raise BusinessError(f"Até {MAX_FIELDS} perguntas por formulário.", code="form_fields")
    if blocks > MAX_BLOCKS:
        raise BusinessError(f"Até {MAX_BLOCKS} blocos de texto ou imagem por formulário.", code="form_fields")
    out, seen = [], set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise BusinessError("Perguntas inválidas.", code="form_fields")
        kind = str(item.get("type") or "")
        if kind not in FIELD_TYPES and kind not in BLOCK_TYPES:
            raise BusinessError(f"Pergunta {index}: tipo inválido.", code="form_fields")
        field_id = str(item.get("id") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9_]{1,40}", field_id) or field_id in seen:
            field_id = f"q{secrets.token_hex(4)}"
        seen.add(field_id)
        if kind in BLOCK_TYPES:
            if kind == "description" and any(o["type"] == "description" for o in out):
                raise BusinessError(f"Bloco {index}: a descrição da vaga já está no formulário.", code="form_fields")
            out.append({"id": field_id, **_clean_block(item, kind, index, account)})
            continue
        label = _clean(item.get("label"), 200)
        if not label:
            raise BusinessError(f"Pergunta {index}: escreva a pergunta.", code="form_fields")
        row = {"id": field_id, "type": kind, "label": label, "help": _clean(item.get("help"), 300),
               "required": bool(item.get("required"))}
        if kind in TYPED:  # texto de exemplo dentro do campo ("Ex.: 3 anos como vendedor")
            row["placeholder"] = _clean(item.get("placeholder"), 120)
        if kind in ("select", "checkboxes"):
            options = [o for o in dict.fromkeys(_clean(o, 120) for o in (item.get("options") or []) if isinstance(o, str)) if o]
            if not options:
                raise BusinessError(f"Pergunta {index} (\"{label}\"): escreva as opções.", code="form_fields")
            if len(options) > MAX_OPTIONS:
                raise BusinessError(f"Pergunta {index}: até {MAX_OPTIONS} opções.", code="form_fields")
            row["options"] = options
        if kind == "file":
            accept = [a for a in (item.get("accept") or DEFAULT_ACCEPT) if a in SAFE_TYPES]
            if not accept:
                raise BusinessError(f"Pergunta {index}: escolha os formatos aceitos.", code="form_fields")
            row["accept"] = list(dict.fromkeys(accept))
        out.append(row)
    if sum(1 for f in out if f["type"] == "file") > MAX_FILE_FIELDS:
        raise BusinessError(f"Até {MAX_FILE_FIELDS} perguntas de arquivo por formulário.", code="form_fields")
    return out


# ── Arquivos ───────────────────────────────────────────────────────────────────────────────────────────────────


def _reject(message="O arquivo não parece um documento válido. Envie PDF, Word ou imagem."):
    raise BusinessError(message, code="attachment_type")


def _check_zip(content, ext):
    """docx/odt são ZIP: confere a estrutura, barra macro e "bomba" de compressão."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            if len(infos) > ZIP_MAX_ENTRIES or sum(i.file_size for i in infos) > ZIP_MAX_UNPACKED:
                _reject()
            names = {i.filename for i in infos}
            lower = [n.lower() for n in names]
            if ext == ".docx":
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    _reject()
                types = archive.read("[Content_Types].xml").lower()
                if any("vbaproject" in n or n.endswith(".bin") for n in lower) or b"macroenabled" in types:
                    _reject("Documento com macro não é aceito. Salve como .docx comum ou PDF.")
            else:  # .odt
                if "mimetype" not in names or archive.read("mimetype").strip() != b"application/vnd.oasis.opendocument.text":
                    _reject()
                if any(n.startswith(("basic/", "scripts/")) for n in lower):
                    _reject("Documento com macro não é aceito. Salve como .odt comum ou PDF.")
    except (zipfile.BadZipFile, KeyError, RuntimeError, ValueError, OSError):
        _reject()


def check_upload(upload, accept):
    """Confere o arquivo de uma pergunta. Devolve a extensão (já validada)."""
    ext = Path(str(upload.name or "")).suffix.lower()
    if ext not in SAFE_TYPES or ext not in accept:
        _reject(f"Formato não aceito. Envie: {', '.join(a.lstrip('.').upper() for a in accept)}.")
    if not upload.size:
        _reject("O arquivo está vazio.")
    if upload.size > MAX_FILE_SIZE:
        _reject("Arquivo maior que 5 MB.")
    content = upload.read()
    upload.seek(0)
    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            _reject()
        # Nome de PDF pode vir com #xx (/J#61vaScript = /JavaScript): desfaz antes de procurar.
        plain = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), content)
        if PDF_DANGER.search(plain):
            _reject("PDF com conteúdo ativo (script, programa ou arquivo embutido) não é aceito.")
    elif ext == ".doc":
        if not content.startswith(OLE_MAGIC):
            _reject()
        if any(name in content for name in OLE_MACRO_NAMES):
            _reject("Documento com macro não é aceito. Salve como .docx comum ou PDF.")
    elif ext in (".docx", ".odt"):
        if not content.startswith(b"PK\x03\x04"):
            _reject()
        _check_zip(content, ext)
    elif ext == ".rtf":
        if not content.startswith(b"{\\rtf"):
            _reject()
        if re.search(rb"\\(object|objdata|objocx|objemb)", content):
            _reject("RTF com objeto embutido não é aceito. Envie PDF ou .docx.")
    elif ext == ".txt":
        if b"\x00" in content:
            _reject()
    elif ext in (".jpg", ".jpeg"):
        if not content.startswith(b"\xff\xd8\xff"):
            _reject()
    elif ext == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        _reject()
    return ext


# ── Público ────────────────────────────────────────────────────────────────────────────────────────────────────


def _accepting(form):
    return form.is_open and not (form.closes_at and form.closes_at < timezone.localdate())


def _account_ok(account):
    return account.is_active and not account.trial_expired() and account.has_module(Module.HR)


def form_from_token(token):
    form = (RecruitmentForm.all_objects.select_related("account", "account__logo", "cover", "position", "store")
            .filter(token=str(token or "")[:64], deleted_at__isnull=True).first())
    if form is None or not _account_ok(form.account):
        raise NotFound("Formulário não encontrado.")
    return form


def with_urls(items, account_id):
    """As perguntas/blocos com a URL de cada imagem (montada aqui: o JSON guarda só o id da imagem da conta).
    Imagem apagada some da página (o bloco fica sem `url` e não aparece)."""
    ids = [i["image"] for i in items or [] if i.get("type") == "image" and i.get("image")]
    urls = {str(img.pk): img.file.url for img in Image.all_objects.filter(
        pk__in=ids, account_id=account_id, deleted_at__isnull=True)} if ids else {}
    return [{**i, "url": urls.get(str(i.get("image")))} if i.get("type") == "image" else i for i in items or []]


def image_url(image):
    return image.file.url if image is not None and image.deleted_at is None and image.file else None


def public_form(form):
    account, store = form.account, form.store
    return {"company": account.name, "title": form.title, "subtitle": form.subtitle, "description": form.description,
            "position": form.position.name if form.position else None,
            "place": " - ".join(p for p in (store.city, store.state) if p) if store else None,
            "cover_url": image_url(form.cover) if form.cover_id else None,
            "logo_url": image_url(account.logo) if form.show_logo and account.logo_id else None,
            "closes_at": form.closes_at, "open": _accepting(form),
            "questions": [i for i in with_urls(form.questions, form.account_id) if i["type"] != "image" or i.get("url")],
            "success_message": form.success_message or DEFAULT_SUCCESS,
            "max_file_mb": MAX_FILE_SIZE // (1024 * 1024), "max_total_mb": MAX_TOTAL_SIZE // (1024 * 1024)}


DEFAULT_SUCCESS = "Recebemos a sua candidatura. Obrigado!"


def public_company(slug):
    """Os formulários abertos da empresa (a página "Trabalhe conosco" do site dela)."""
    account = Account.objects.filter(slug=str(slug or "")[:50]).first()
    if account is None or not _account_ok(account):
        raise NotFound("Empresa não encontrada.")
    forms = [f for f in RecruitmentForm.all_objects.filter(account=account, deleted_at__isnull=True, is_open=True)
             .select_related("position", "store").order_by("-created_at") if _accepting(f)]
    return {"company": account.name, "forms": [
        {"token": f.token, "title": f.title, "position": f.position.name if f.position else None,
         "place": " - ".join(p for p in (f.store.city, f.store.state) if p) if f.store else None,
         "closes_at": f.closes_at} for f in forms]}


class _Invalid(Exception):
    """Resposta recusada: a mensagem vai embaixo do campo (por isso não repete o nome da pergunta)."""


def phone_problem(text):
    """Telefone brasileiro com DDD: 10 dígitos (fixo) ou 11 (celular, começa com 9). `None` = certo."""
    digits = re.sub(r"\D", "", text or "")
    if len(digits) not in (10, 11):
        return "Telefone com DDD: 10 dígitos (fixo) ou 11 (celular)."
    if "0" in digits[:2]:
        return "DDD inválido."
    if len(digits) == 11 and digits[2] != "9":
        return "Celular começa com 9 depois do DDD."
    return None


def _answer(field, value):
    """Resposta de uma pergunta (sem arquivo), conferida e limpa. `None` = em branco."""
    kind = field["type"]
    if kind == "checkboxes":
        values = value if isinstance(value, list) else []
        chosen = [v for v in field["options"] if v in values]
        return chosen or None
    if isinstance(value, (list, dict)):
        raise _Invalid("Resposta inválida.")
    text = str(value or "").strip()
    if not text:
        return None
    limit = MAX_TEXT.get(kind, 300)
    if len(text) > limit:
        raise _Invalid(f"Até {limit} caracteres (você escreveu {len(text)}).")
    if kind == "select" and text not in field["options"]:
        raise _Invalid("Escolha uma das opções.")
    if kind == "email":
        try:
            validate_email(text)
        except DjangoValidationError:
            raise _Invalid("E-mail inválido (ex.: nome@email.com).") from None
    if kind == "phone" and (problem := phone_problem(text)):
        raise _Invalid(problem)
    if kind == "number" and not re.fullmatch(r"-?\d+([.,]\d+)?", text):
        raise _Invalid("Digite só números (ex.: 3 ou 2,5).")
    if kind == "date":
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise _Invalid("Data inválida.") from None
        if not 1900 <= day.year <= 2100:
            raise _Invalid("Data inválida.")
    return text if kind == "long_text" else " ".join(text.split())


def _who(payload):
    """Nome, CPF, e-mail e telefone do candidato e o que está errado em cada um ({campo: motivo})."""
    name, email, phone = _clean(payload.get("name"), 160), str(payload.get("email") or "").strip()[:254], \
        _clean(payload.get("phone"), 32)
    cpf = re.sub(r"\D", "", str(payload.get("cpf") or ""))[:20]
    problems = {}
    if not name:
        problems["name"] = "Informe o seu nome completo."
    elif len(name.split()) < 2 or len(name) < 5:
        problems["name"] = "Informe nome e sobrenome."
    if not cpf:
        problems["cpf"] = "Informe o seu CPF."
    elif not is_valid_cpf(cpf):
        problems["cpf"] = "CPF inválido: confira os números."
    try:
        validate_email(email)
    except DjangoValidationError:
        problems["email"] = "Informe um e-mail válido (ex.: nome@email.com)." if email else "Informe o seu e-mail."
    if not phone:
        problems["phone"] = "Informe um telefone com DDD."
    elif problem := phone_problem(phone):
        problems["phone"] = problem
    return name, cpf, email, phone, problems


ALREADY_APPLIED = "Já recebemos uma candidatura com este CPF para esta vaga. Não é preciso enviar de novo."


@transaction.atomic
def submit(token, payload, files, ip=None):
    """Grava a candidatura. `payload`: {name, email, phone, answers: {id: valor}, website (isca)}; arquivos em
    `file_<id da pergunta>`. Devolve a candidatura (ou None quando o envio é de robô e foi descartado em silêncio)."""
    form = form_from_token(token)
    if not _accepting(form):
        raise BusinessError("Este formulário não está recebendo candidaturas.", code="form_closed")
    if not isinstance(payload, dict):
        raise BusinessError("Dados inválidos.", code="answer_invalid")
    if str(payload.get("website") or "").strip():  # campo escondido: só robô preenche
        return None
    name, cpf, email, phone, problems = _who(payload)
    raw_answers = payload.get("answers") if isinstance(payload.get("answers"), dict) else {}
    answers, uploads, wrong = [], [], {}  # `wrong`: {id da pergunta: motivo}
    for field in form.questions or []:
        if is_block(field):  # título, parágrafo, aviso, imagem: só se leem
            continue
        if field["type"] == "file":
            upload = files.get(f"file_{field['id']}") if files else None
            if upload is None:
                if field.get("required"):
                    wrong[field["id"]] = "Envie o arquivo."
                answers.append({"id": field["id"], "label": field["label"], "type": "file", "value": None})
                continue
            try:
                ext = check_upload(upload, field.get("accept") or DEFAULT_ACCEPT)
            except BusinessError as error:
                wrong[field["id"]] = str(error.detail)
                continue
            uploads.append((field, upload, ext))
            answers.append({"id": field["id"], "label": field["label"], "type": "file",
                            "value": Path(upload.name).name[:200]})
            continue
        try:
            value = _answer(field, raw_answers.get(field["id"]))
        except _Invalid as error:
            wrong[field["id"]] = str(error)
            continue
        if value is None and field.get("required"):
            wrong[field["id"]] = "Escolha pelo menos uma opção." if field["type"] == "checkboxes" else (
                "Escolha uma opção." if field["type"] == "select" else "Responda esta pergunta.")
        answers.append({"id": field["id"], "label": field["label"], "type": field["type"], "value": value})
    if wrong:
        problems["answers"] = wrong
    if "cpf" not in problems and _applied(form, cpf):
        problems["cpf"] = ALREADY_APPLIED
    if problems:
        # Cada motivo no campo dele: {"email": [...], "answers": {"<id da pergunta>": [...]}} → a página marca o campo.
        raise BusinessError(problems, code="answer_invalid")
    if sum(upload.size for _field, upload, _ext in uploads) > MAX_TOTAL_SIZE:
        raise BusinessError(f"Os arquivos juntos passam de {MAX_TOTAL_SIZE // (1024 * 1024)} MB. Envie arquivos menores "
                            "(PDF costuma ser o menor).", code="attachment_size")
    since = timezone.now() - timedelta(hours=DEDUP_HOURS)
    if JobApplication.all_objects.filter(form=form, email__iexact=email, created_at__gte=since,
                                         deleted_at__isnull=True).exists():
        raise BusinessError("Recebemos a sua candidatura para esta vaga. Obrigado!", code="already_applied")

    try:
        with transaction.atomic():  # dois envios com o mesmo CPF ao mesmo tempo: a constraint barra o segundo
            application = JobApplication.all_objects.create(account_id=form.account_id, form=form, name=name, cpf=cpf,
                                                             email=email, phone=phone, answers=answers, ip=ip)
    except IntegrityError:
        raise BusinessError({"cpf": ALREADY_APPLIED}, code="answer_invalid") from None
    for field, upload, ext in uploads:
        original = Path(upload.name).name[:200]
        row = RecordAttachment(account_id=form.account_id, entity="jobapplication", object_id=str(application.pk),
                               name=original, content_type=SAFE_TYPES[ext], size=upload.size, note=field["label"][:255])
        row.file.save(f"x{ext}", upload, save=False)  # nome aleatório (record_attachment_path); o original só no banco
        row.save()
    _notify(form, application)
    return application


def _applied(form, cpf):
    return JobApplication.all_objects.filter(form=form, cpf=cpf, deleted_at__isnull=True).exists()


def _notify(form, application):
    url = f"/cadastros/candidaturas/{application.pk}"
    title = f"Nova candidatura: {application.name}"
    body = f"Formulário \"{form.title}\"."
    followers = RecordFollower.all_objects.filter(account_id=form.account_id, entity="recruitmentform",
                                                  object_id=str(form.pk), deleted_at__isnull=True).select_related("user")
    targets = {f.user_id: f.user for f in followers if f.user and f.user.is_active}
    for user in notifications.recipients(form.account, "hr.view", form.store):
        targets.setdefault(user.pk, user)
    for user in targets.values():
        notifications.send(account=form.account, title=title, body=body, url=url, entity="jobapplication",
                           object_id=application.pk, recipient=user, permission="hr.view")
