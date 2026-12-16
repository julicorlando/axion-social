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
