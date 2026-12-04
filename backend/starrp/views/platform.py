"""Gestão dos assinantes pela conta master (sem entrar no admin do Django).

Só o admin da conta MASTER (ou o superusuário) entra; para qualquer outra conta, estas rotas não existem (404).
Mostra só dados de cadastro e da assinatura de cada conta — nada de segredo (chaves, certificados, tokens).

GET  /api/v1/platform/accounts/?search=&state=trial|active|blocked|suspended
GET  /api/v1/platform/plans/
POST /api/v1/platform/accounts/<id>/plan/     {"plan": id, "status": "trial"|"active"|"past_due"|"canceled", "trial_days"?}
POST /api/v1/platform/accounts/<id>/trial/    {"days": 1..90}   estende o teste grátis
POST /api/v1/platform/accounts/<id>/status/   {"status": "active"|"suspended"}
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from starrp.core.audit import client_ip
from starrp.core.errors import BusinessError
from starrp.core.permissions import is_account_admin
from starrp.models import Account, AuditLog, Plan, Store, Subscription, UserProfile


class IsMasterAdmin(BasePermission):
    """Admin da conta master. Fora dela a rota "não existe" (404, não 403: não revela que há uma gestão)."""

    def has_permission(self, request, view):
        account = getattr(request, "account", None)
        if account is None or not account.is_master or not is_account_admin(request.user):
            raise Http404
        return True


def _state(account, now):
    if account.status != Account.Status.ACTIVE:
        return "suspended"
    if account.trial_expired(now):
        return "blocked"
    return "trial" if account.trial_until() else "active"


def _counts(ids):
    users = dict(UserProfile.all_objects.filter(account_id__in=ids, deleted_at__isnull=True, is_active=True)
                 .values_list("account_id").annotate(n=Count("id")))
    stores = dict(Store.all_objects.filter(account_id__in=ids, deleted_at__isnull=True)
                  .values_list("account_id").annotate(n=Count("id")))
    return users, stores


def _rows(accounts, now):
    users, stores = _counts([a.pk for a in accounts])
    return [_row(a, now, users.get(a.pk, 0), stores.get(a.pk, 0)) for a in accounts]


def _row(account, now, users, stores):
    sub = account._subscription()
    until = account.trial_until()
    return {
        "id": str(account.pk), "name": account.name, "document": account.document, "email": account.email,
        "phone": account.phone, "created_at": account.created_at, "status": account.status, "is_master": account.is_master,
        "state": _state(account, now), "trial_ends_at": until,
        "trial_days_left": max(0, (until - now).days + (1 if (until - now).seconds else 0)) if until else None,
        "plan": {"id": str(sub.plan_id), "name": sub.plan.name, "monthly_price": str(sub.plan.monthly_price)} if sub else None,
        "subscription_status": sub.status if sub else None,
        "users": users, "stores": stores,
    }


def _account(pk):
    account = Account.objects.select_related("subscription__plan").filter(pk=pk).first()
    if account is None:
        raise Http404
    return account


class PlatformAccountsView(APIView):
    permission_classes = [IsMasterAdmin]

    def get(self, request):
        now = timezone.now()
        qs = Account.objects.select_related("subscription__plan").order_by("-created_at")
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(document__icontains=search) | Q(email__icontains=search))
        rows = _rows(list(qs[:500]), now)
        state = request.query_params.get("state")
        counts = {key: sum(1 for r in rows if r["state"] == key) for key in ("trial", "active", "blocked", "suspended")}
        if state:
            rows = [r for r in rows if r["state"] == state]
        return Response({"results": rows, "counts": counts})


class PlatformPlansView(APIView):
    permission_classes = [IsMasterAdmin]

    def get(self, request):
        plans = Plan.objects.filter(is_active=True).order_by("sort_order", "monthly_price")
        return Response({"results": [{"id": str(p.pk), "code": p.code, "name": p.name, "monthly_price": str(p.monthly_price),
                                      "trial_days": p.trial_days} for p in plans]})


class PlanInput(serializers.Serializer):
    plan = serializers.PrimaryKeyRelatedField(queryset=Plan.objects.filter(is_active=True))
    status = serializers.ChoiceField(choices=Subscription.Status.choices, default=Subscription.Status.ACTIVE)
    trial_days = serializers.IntegerField(min_value=1, max_value=90, required=False)


class TrialInput(serializers.Serializer):
    days = serializers.IntegerField(min_value=1, max_value=90)


class StatusInput(serializers.Serializer):
    status = serializers.ChoiceField(choices=[Account.Status.ACTIVE, Account.Status.SUSPENDED])


class PlatformAccountActionView(APIView):
    permission_classes = [IsMasterAdmin]

    @transaction.atomic
    def post(self, request, pk, action):
        account = _account(pk)
        now = timezone.now()
        if action == "plan":
            data = PlanInput(data=request.data)
            data.is_valid(raise_exception=True)
            plan, status = data.validated_data["plan"], data.validated_data["status"]
            sub = account._subscription() or Subscription(account=account)
            sub.plan, sub.status = plan, status
            if status == Subscription.Status.TRIAL:
                days = data.validated_data.get("trial_days") or plan.trial_days or 7
                sub.trial_ends_at = now + timedelta(days=days)
            elif status == Subscription.Status.ACTIVE and sub.current_period_start is None:
                sub.current_period_start = now
            sub.save()
            reason = f"Plano {plan.name} ({sub.get_status_display()}) pela conta master"
        elif action == "trial":
            data = TrialInput(data=request.data)
            data.is_valid(raise_exception=True)
            days, sub = data.validated_data["days"], account._subscription()
            if sub is not None and sub.status != Subscription.Status.TRIAL:
                raise BusinessError("A conta já tem um plano ativo: não está em teste.", code="not_trial")
            base = max(now, account.trial_until() or now)
            if sub is not None:
                sub.trial_ends_at = base + timedelta(days=days)
                sub.save(update_fields=["trial_ends_at", "updated_at"])
            account.trial_ends_at = base + timedelta(days=days)
            account.save(update_fields=["trial_ends_at", "updated_at"])
            reason = f"Teste grátis estendido em {days} dia(s) pela conta master"
        elif action == "status":
            data = StatusInput(data=request.data)
            data.is_valid(raise_exception=True)
            if account.is_master:
                raise BusinessError("A conta master não pode ser suspensa por aqui.", code="master_account")
            account.status = data.validated_data["status"]
            account.save(update_fields=["status", "updated_at"])
            reason = f"Conta {account.get_status_display().lower()} pela conta master"
        else:
            raise Http404
        # No histórico da conta master (quem mexeu em qual assinante); a assinatura guarda o seu no simple_history.
        AuditLog.all_objects.create(account=request.account, actor=request.user, action=AuditLog.Action.UPDATED,
                                    entity="account", object_id=str(account.pk), reason=f"{account.name}: {reason}"[:255],
                                    ip_address=client_ip(request))
        return Response(_rows([_account(account.pk)], now)[0])
