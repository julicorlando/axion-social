from celery import shared_task

from apps.social_accounts.models import SocialAccount

from .services import sync_account


@shared_task
def sync_all_accounts():
    n = 0
    for acc in SocialAccount.objects.filter(status=SocialAccount.STATUS_CONNECTED, company__status__in=["ATIVA", "TESTE"]):
        if sync_account(acc):
            n += 1
    return n


@shared_task
def sync_one_account(account_id):
    acc = SocialAccount.objects.filter(pk=account_id).first()
    return bool(acc and sync_account(acc))


def _connected():
    return SocialAccount.objects.filter(status=SocialAccount.STATUS_CONNECTED,
                                        company__status__in=["ATIVA", "TESTE"])


@shared_task
def quick_sync_all():
    from .realtime import quick_sync

    return sum(1 for acc in _connected() if quick_sync(acc))


@shared_task
def quick_sync_company(company_id):
    from .realtime import quick_sync

    return sum(1 for acc in _connected().filter(company_id=company_id) if quick_sync(acc))


@shared_task
def recent_insights_all():
    from .realtime import recent_insights

    return sum(recent_insights(acc) for acc in _connected())


@shared_task
def backfill_account_task(account_id, days=30):
    from .services import backfill_account

    acc = SocialAccount.objects.filter(pk=account_id).first()
    return backfill_account(acc, days) if acc else 0
