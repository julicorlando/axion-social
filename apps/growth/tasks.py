import logging

from celery import shared_task
from django.urls import reverse

from apps.accounts.models import User
from apps.companies.models import Company
from apps.notifications.services import notify_user

from . import competitors, planner, reels, report
from .models import ReportSettings

logger = logging.getLogger(__name__)


@shared_task
def refresh_competitors_task(company_id=None):
    company = Company.objects.filter(pk=company_id).first() if company_id else None
    if company_id and not company:
        return 0
    return competitors.refresh_all(company)


@shared_task
def send_monthly_reports():
    sent = 0
    for cfg in ReportSettings.objects.filter(active=True).select_related("company"):
        try:
            report.send_report(cfg.company)
            sent += 1
        except Exception as exc:  # noqa: BLE001 — falha numa empresa não impede as demais
            cfg.last_error = str(exc)[:300]
            cfg.save(update_fields=["last_error"])
            logger.warning("Relatório mensal de %s falhou: %s", cfg.company, exc)
    return sent


@shared_task(time_limit=1200, soft_time_limit=1100)
def monthly_plan_task(company_id, user_id, goal, per_week, niche):
    company = Company.objects.get(pk=company_id)
    user = User.objects.get(pk=user_id)
    try:
        pubs = planner.generate(company, user, goal, per_week, niche)
    except Exception as exc:  # noqa: BLE001 — o usuário recebe o motivo na notificação
        notify_user(user, "Planejamento com IA não concluído", str(exc)[:400], company=company, level="error",
                    link=reverse("growth:plan"))
        return 0
    notify_user(user, "Planejamento do mês pronto",
                f"{len(pubs)} publicações com arte foram criadas e aguardam aprovação.", company=company,
                level="success", link=reverse("publications:approvals"))
    return len(pubs)


@shared_task(time_limit=1200, soft_time_limit=1100)
def make_reel_task(asset_id, user_id, options):
    from apps.media_library.models import MediaAsset

    asset = MediaAsset.objects.get(pk=asset_id)
    user = User.objects.get(pk=user_id)
    try:
        video, cover = reels.make_reel(asset, user, **options)
    except Exception as exc:  # noqa: BLE001
        notify_user(user, "Reels não gerado", str(exc)[:400], company=asset.company, level="error",
                    link=reverse("growth:reels"))
        return None
    link = reverse("publications:create") + f"?midia={video.pk}&tipo=REELS" + (f"&capa={cover.pk}" if cover else "")
    notify_user(user, "Reels pronto", "O vídeo editado e a capa estão na biblioteca. Clique para publicar.",
                company=asset.company, level="success", link=link)
    return video.pk


AUDIT_LIMIT = 900
MAX_ATTEMPTS = 2


def wake_audits():
    try:
        profile_audit_task.apply_async(expires=90, retry=False)
    except Exception:
        logger.exception("Agendador retomará a fila de análises")


@shared_task
def recover_profile_audits():
    from django.utils import timezone

    from .models import AuditSlot, ProfileAudit
    if AuditSlot.objects.filter(expires__gt=timezone.now()).exists():
        return
    if ProfileAudit.objects.filter(status=ProfileAudit.STATUS_PENDING).exists():
        wake_audits()


def _retry_or_finish(audit):
    from django.utils import timezone
    if audit.audit_attempts < MAX_ATTEMPTS:
        audit.audit_started = None
        audit.save(update_fields=["audit_started"])
        return
    audit.finished_at = timezone.now()
    msg = "Não foi possível concluir após duas tentativas. Você pode refazer a análise."
    if audit.score is not None and audit.metrics:
        audit.status, audit.ai_text, audit.ai_error = audit.STATUS_DONE, "", msg
    else:
        audit.status, audit.error = audit.STATUS_ERROR, msg
    audit.save(update_fields=["status", "ai_text", "ai_error", "error", "finished_at"])


@shared_task(time_limit=AUDIT_LIMIT, soft_time_limit=AUDIT_LIMIT - 30)
def profile_audit_task(audit_id=None):
    # Mensagens antigas também apenas acordam a fila. A ordem vem do banco.
    from datetime import timedelta
    from uuid import uuid4

    from django.db import transaction
    from django.utils import timezone

    from .audit import AuditStopped, run_audit
    from .models import AuditSlot, ProfileAudit

    token = uuid4().hex
    pending = ProfileAudit.objects.filter(status=ProfileAudit.STATUS_PENDING)
    with transaction.atomic():
        slot, _ = AuditSlot.objects.select_for_update().get_or_create(pk=1)
        now = timezone.now()
        if slot.expires and slot.expires > now:
            return "OCUPADO"
        # O prazo excede o limite rígido do Celery. Uma reserva vencida indica interrupção.
        for old in pending.select_for_update().filter(audit_started__isnull=False):
            _retry_or_finish(old)
        audit = pending.select_for_update().order_by("queued_at", "pk").first()
        if not audit:
            return "VAZIA"
        slot.owner = token
        slot.expires = now + timedelta(seconds=AUDIT_LIMIT + 30)
        slot.save()
        audit.audit_attempts += 1
        audit.audit_started = now
        audit.save(update_fields=["audit_attempts", "audit_started"])

    try:
        try:
            run_audit(audit)
        except AuditStopped:
            return "INTERROMPIDA"
        except Exception:
            logger.exception("Análise %s, tentativa %s", audit.pk, audit.audit_attempts)
            with transaction.atomic():
                current = pending.select_for_update().filter(pk=audit.pk, audit_started=now).first()
                if not current:
                    return "INTERROMPIDA"
                _retry_or_finish(current)
                audit = current
        if audit.status != audit.STATUS_PENDING and audit.created_by:
            ok = audit.status == audit.STATUS_DONE and not audit.ai_error
            notify_user(audit.created_by, f"Análise de @{audit.username} {'pronta' if ok else 'incompleta'}",
                        audit.error or audit.ai_error or f"Nota {audit.score}/100.", company=audit.company,
                        level="success" if ok else "error", link=reverse("growth:audit_detail", args=[audit.pk]))
        return audit.status
    finally:
        if AuditSlot.objects.filter(pk=1, owner=token).update(owner="", expires=None) and pending.exists():
            wake_audits()


@shared_task
def performance_alerts():
    from datetime import timedelta

    from django.utils import timezone

    from apps.notifications.models import Notification
    from apps.notifications.services import notify_company
    from apps.social_accounts.models import SocialAccount

    from .strategy import performance

    now = timezone.now()
    count = 0
    for account in SocialAccount.objects.filter(status=SocialAccount.STATUS_CONNECTED,
            company__status__in=["ATIVA", "TESTE"]).select_related("company"):
        _, _, change = performance(account, now)
        if change is None or change >= -20:
            continue
        title = f"Queda de desempenho: @{account.username}"[:160]
        if Notification.objects.filter(company=account.company, title=title,
                                       created_at__gte=now - timedelta(days=7)).exists():
            continue
        notify_company(account.company, title, f"Média de interações por publicação caiu {abs(change)}% "
                       "em comparação com os 30 dias anteriores (mínimo de 3 mídias por período).",
                       level="warning", link=reverse("growth:strategy") + f"?account={account.pk}")
        count += 1
    return count
