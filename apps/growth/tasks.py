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


# A reserva dura mais que o limite rígido do worker.
AUDIT_LIMIT = 300
MAX_ATTEMPTS = 3


@shared_task
def recover_profile_audits():
    from datetime import timedelta
    from django.db.models import Q
    from django.utils import timezone
    from .models import ProfileAudit

    now = timezone.now()
    due = ProfileAudit.objects.filter(status=ProfileAudit.STATUS_PENDING).filter(
        Q(audit_started__isnull=True, created_at__lte=now - timedelta(minutes=1)) |
        Q(audit_started__lte=now - timedelta(seconds=AUDIT_LIMIT + 30))
    ).order_by("created_at", "pk")
    ids = list(due.values_list("pk", flat=True)[:50])
    for pk in ids:
        profile_audit_task.apply_async(args=[pk], expires=120)
    return len(ids)


@shared_task(time_limit=AUDIT_LIMIT, soft_time_limit=AUDIT_LIMIT - 20)
def profile_audit_task(audit_id):
    from datetime import timedelta
    from django.db import transaction
    from django.utils import timezone
    from .audit import run_audit
    from .models import ProfileAudit

    with transaction.atomic():
        audit = ProfileAudit.objects.select_for_update().filter(
            pk=audit_id, status=ProfileAudit.STATUS_PENDING).first()
        now = timezone.now()
        if not audit or (audit.audit_started and audit.audit_started > now - timedelta(seconds=AUDIT_LIMIT + 30)):
            return "IGNORADA"
        exhausted = audit.audit_attempts >= MAX_ATTEMPTS
        if exhausted:
            audit.audit_started = now
            audit.save(update_fields=["audit_started"])
        else:
            audit.audit_attempts += 1
            audit.audit_started = now
            audit.save(update_fields=["audit_attempts", "audit_started"])

    if not exhausted:
        try:
            run_audit(audit)
        except Exception:
            logger.exception("Análise %s interrompida na tentativa %s", audit_id, audit.audit_attempts)
            if audit.audit_attempts < MAX_ATTEMPTS:
                # O próximo ciclo do Beat poderá retomar após um minuto.
                ProfileAudit.objects.filter(pk=audit_id, status=ProfileAudit.STATUS_PENDING).update(
                    audit_started=timezone.now() - timedelta(seconds=AUDIT_LIMIT - 30))
                return "AGUARDANDO"
            exhausted = True
    if exhausted:
        audit.refresh_from_db()
        if audit.status != ProfileAudit.STATUS_PENDING:
            return audit.status
        audit.finished_at = timezone.now()
        msg = "Tempo esgotado ou falha após três tentativas. Tente novamente."
        if audit.score is not None and audit.metrics:
            audit.status = ProfileAudit.STATUS_DONE
            audit.ai_text, audit.ai_error = "", msg
        else:
            audit.status, audit.error = ProfileAudit.STATUS_ERROR, msg
        audit.save(update_fields=["status", "ai_text", "ai_error", "error", "finished_at"])
    if audit.created_by:
        ok = audit.status == ProfileAudit.STATUS_DONE
        notify_user(audit.created_by, f"Análise de @{audit.username} {'pronta' if ok else 'não concluída'}",
                    audit.error or (f"Nota {audit.score}/100." if ok else ""), company=audit.company,
                    level="success" if ok else "error", link=reverse("growth:audit_detail", args=[audit.pk]))
    return audit.status
