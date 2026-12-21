from celery import shared_task

from apps.companies.models import Company

from .models import AdsConnection
from .services import sync_company


@shared_task
def sync_all_ads():
    n = 0
    for conn in AdsConnection.objects.exclude(access_token="").select_related("company"):
        if conn.company.status not in ("ATIVA", "TESTE"):
            continue
        n += sync_company(conn.company)
    return n


@shared_task
def sync_company_ads(company_id):
    company = Company.objects.filter(pk=company_id).first()
    return sync_company(company) if company else 0
