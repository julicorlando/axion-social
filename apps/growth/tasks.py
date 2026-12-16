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


@shared_task(time_limit=1500, soft_time_limit=1400)
def profile_audit_task(audit_id):
    from .audit import run_audit
    from .models import ProfileAudit

    audit = ProfileAudit.objects.select_related("company", "created_by").get(pk=audit_id)
    run_audit(audit)
    if audit.created_by:
        ok = audit.status == ProfileAudit.STATUS_DONE
        notify_user(audit.created_by, f"Análise de @{audit.username} {'pronta' if ok else 'não concluída'}",
                    audit.error or (f"Nota {audit.score}/100." if ok else ""), company=audit.company,
                    level="success" if ok else "error", link=reverse("growth:audit_detail", args=[audit.pk]))
    return audit.status
