"""Agenda (do sistema todo): quem vê cada evento, o calendário montado e os lembretes.

- O evento só aparece para quem criou e para quem foi marcado para ser avisado (`attendees`); só quem criou altera.
- Marcado num evento (ao criar ou depois): recebe a notificação na hora. Antes do início, o lembrete
  (`remind_minutes`) vai para todos; mudar o início libera um lembrete novo.
- O calendário (`feed`) junta, no intervalo pedido: os eventos da pessoa, o prazo das tarefas dos quadros em que ela
  é membro (módulo `boards`) e as férias (módulo `hr`, para quem vê o RH, nas filiais dela).
"""
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from starrp.core.errors import BusinessError
from starrp.core.permissions import has_permission_code
from starrp.models import CalendarEvent, Module, Notification, Task, Vacation
from starrp.services import boards, notifications
from starrp.services.records import _people, _user

MAX_RANGE_DAYS = 120
CATEGORY_COLOR = {"appointment": "blue", "meeting": "purple", "deadline": "red", "day_off": "green", "hr": "teal",
                  "training": "orange", "interview": "pink"}


def visible_events(qs, user):
    return qs.filter(Q(created_by=user) | Q(attendees=user)).distinct()


def _local(moment):
    return timezone.localtime(moment) if moment else None


def when_text(event):
    start = _local(event.start_at)
    if event.all_day:
        end = _local(event.end_at)
        return f"{start:%d/%m}" if start.date() == end.date() else f"{start:%d/%m} a {end:%d/%m}"
    return f"{start:%d/%m} às {start:%H:%M}"


def check(event):
    """Fim depois do início; dia inteiro vai de 00:00 do primeiro dia às 23:59 do último."""
    if event.end_at is None:
        event.end_at = event.start_at + (timedelta(hours=1) if not event.all_day else timedelta())
    if event.all_day:
        first, last = _local(event.start_at).date(), _local(event.end_at).date()
        if last < first:
            raise BusinessError({"end_at": ["O fim vem antes do início."]}, code="invalid_dates")
        tz = timezone.get_current_timezone()
        event.start_at = timezone.make_aware(datetime.combine(first, time.min), tz)
        event.end_at = timezone.make_aware(datetime.combine(last, time(23, 59)), tz)
    elif event.end_at < event.start_at:
        raise BusinessError({"end_at": ["O fim vem antes do início."]}, code="invalid_dates")
    if (event.end_at - event.start_at).days > 366:
        raise BusinessError({"end_at": ["Um evento dura no máximo um ano."]}, code="invalid_dates")


def notify_invited(event, user_ids, actor):
    for person in _people(event.account_id).filter(pk__in=user_ids).exclude(pk=actor.pk):
        notifications.send(account=event.account, recipient=person, category=Notification.Category.AGENDA,
                           title=f"{_user(actor)} marcou você num evento", body=f"{event.title} — {when_text(event)}",
                           url=f"/?agenda={_local(event.start_at):%Y-%m-%d}", entity="event", object_id=event.pk)


def reminders(now=None):
    """Lembretes dos eventos que começam dentro do aviso pedido (e não começaram há mais de 10 minutos)."""
    now = now or timezone.now()
    sent = 0
    due = CalendarEvent.all_objects.filter(deleted_at__isnull=True, remind_minutes__isnull=False, reminded_at__isnull=True,
                                           start_at__lte=now + timedelta(days=8)).select_related("account", "created_by")
    for event in due:
        if event.start_at - timedelta(minutes=event.remind_minutes) > now:
            continue  # ainda não é hora
        if event.start_at >= now - timedelta(minutes=10):
            people = {u.pk: u for u in event.attendees.filter(is_active=True)}
            if event.created_by_id and event.created_by.is_active:
                people.setdefault(event.created_by_id, event.created_by)
            for person in people.values():
                notifications.send(account=event.account, recipient=person, category=Notification.Category.AGENDA,
                                   title=f"Lembrete: {event.title}", body=when_text(event) + (
                                       f" — {event.location}" if event.location else ""),
                                   url=f"/?agenda={_local(event.start_at):%Y-%m-%d}", entity="event", object_id=event.pk)
                sent += 1
        CalendarEvent.all_objects.filter(pk=event.pk).update(reminded_at=now)
    return sent


# ── Calendário ───────────────────────────────────────────────────────────────────────────────────────────────


def _range(params):
    try:
        start = datetime.strptime(str(params.get("start", "")), "%Y-%m-%d").date()
        end = datetime.strptime(str(params.get("end", "")), "%Y-%m-%d").date()
    except ValueError:
        raise BusinessError({"start": ["Informe start e end no formato AAAA-MM-DD."]}, code="invalid_range") from None
    if end < start or (end - start).days > MAX_RANGE_DAYS:
        raise BusinessError({"end": [f"Intervalo de até {MAX_RANGE_DAYS} dias."]}, code="invalid_range")
    return start, end


def event_item(event, user):
    return {
        "key": f"event:{event.pk}", "kind": "event", "id": str(event.pk), "title": event.title,
        "start": _local(event.start_at).isoformat(), "end": _local(event.end_at).isoformat(), "all_day": event.all_day,
        "color": CATEGORY_COLOR.get(event.category, "blue"), "category": event.category,
        "category_label": event.get_category_display(), "location": event.location, "description": event.description,
        "mine": event.created_by_id == user.pk, "owner": _user(event.created_by),
        "attendees": [{"id": u.pk, "name": _user(u)} for u in event.attendees.all()],
        "remind_minutes": event.remind_minutes,
        "employee": str(event.employee_id) if event.employee_id else None,
        "employee_name": event.employee.name if event.employee_id else None,
    }


def feed(user, account, params):
    start, end = _range(params)
    tz = timezone.get_current_timezone()
    first = timezone.make_aware(datetime.combine(start, time.min), tz)
    last = timezone.make_aware(datetime.combine(end, time.max), tz)
    items = []
    events = visible_events(CalendarEvent.objects.filter(start_at__lte=last, end_at__gte=first), user) \
        .select_related("created_by", "employee").prefetch_related("attendees")
    items += [event_item(e, user) for e in events]
    if account.has_module(Module.BOARDS):
        tasks = boards.visible_tasks(Task.objects.filter(due_date__range=(start, end), is_archived=False,
                                                         board__is_archived=False), user) \
            .select_related("board").prefetch_related("assignees")
        for t in tasks:
            day = t.due_date.isoformat()
            items.append({
                "key": f"task:{t.pk}", "kind": "task", "id": str(t.pk), "title": t.title,
                "start": f"{day}T{t.due_time:%H:%M}" if t.due_time else day, "end": None, "all_day": not t.due_time,
                "color": t.board.color, "board": t.board.name, "board_id": str(t.board_id), "done": bool(t.completed_at),
                "priority": t.priority, "assigned_to_me": any(u.pk == user.pk for u in t.assignees.all()),
                "url": boards.board_url(t.board_id, t.pk),
            })
    if account.has_module(Module.HR) and has_permission_code(user, "hr.view"):
        rows = Vacation.objects.filter(start_date__lte=end, end_date__gte=start) \
            .exclude(status=Vacation.Status.CANCELED).select_related("employee")
        items += [{"key": f"vacation:{v.pk}", "kind": "vacation", "id": str(v.pk), "title": f"Férias: {v.employee.name}",
                   "start": v.start_date.isoformat(), "end": v.end_date.isoformat(), "all_day": True, "color": "teal",
                   "url": f"/cadastros/ferias/{v.pk}"} for v in rows]
    items.sort(key=lambda i: (i["start"][:10], not i["all_day"], i["start"]))
    return {"start": start.isoformat(), "end": end.isoformat(), "items": items}
