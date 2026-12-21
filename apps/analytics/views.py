import csv

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.companies.mixins import company_required
from apps.social_accounts.models import SocialAccount

from . import selectors
from .models import AccountInsightSnapshot

TABS = [("visao-geral", "Visão geral"), ("crescimento", "Crescimento"), ("engajamento", "Engajamento"),
        ("desempenho", "Desempenho"), ("reels", "Reels e ações"), ("publico", "Público"),
        ("personalizado", "Relatório personalizado")]


def _account(request):
    aid = request.GET.get("conta")
    return SocialAccount.objects.filter(company=request.company, pk=aid).first() if aid and aid.isdigit() else None


@company_required("analytics.view")
def report(request, tab="visao-geral"):
    if tab not in dict(TABS):
        tab = "visao-geral"
    company = request.company
    key, start, end = selectors.resolve_period(request, company.timezone)
    account = _account(request)
    ctx = {
        "tab": tab, "tabs": TABS, "period_key": key, "periods": selectors.PERIODS, "start": start, "end": end,
        "accounts": SocialAccount.objects.filter(company=company), "account": account,
        "summary": selectors.account_summary(company, start, end, account),
        "series": selectors.daily_series(company, start, end, account),
        "media": selectors.media_breakdown(company, start, end, company.timezone, account),
        "monthly": selectors.monthly_comparison(company, account=account),
        "flow": selectors.followers_flow(company, start, end, account),
    }
    if tab == "reels":
        ctx["retention"] = selectors.reels_retention(company, start, end, company.timezone, account)
        ctx["actions"] = selectors.media_actions(company, start, end, account)
    if tab == "publico":
        ctx["audience"] = selectors.audience(company, account)
    if tab == "personalizado" and request.GET.get("exportar") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="relatorio-{start}-{end}.csv"'
        resp.write("﻿")
        w = csv.writer(resp, delimiter=";")
        w.writerow(["Data", "Conta", "Seguidores", "Alcance", "Visualizações", "Interações", "Curtidas",
                    "Comentários", "Compartilhamentos", "Salvamentos", "Métricas indisponíveis"])
        qs = AccountInsightSnapshot.objects.filter(company=company, date__gte=start, date__lte=end)
        if account:
            qs = qs.filter(social_account=account)
        for s in qs.select_related("social_account").order_by("date"):
            w.writerow([s.date.strftime("%d/%m/%Y"), f"@{s.social_account.username}"] +
                       ["" if v is None else v for v in (s.followers_count, s.reach, s.views, s.total_interactions,
                                                          s.likes, s.comments, s.shares, s.saves)] +
                       [", ".join(s.unavailable_metrics)])
        return resp
    return render(request, "analytics/report.html", ctx)


@company_required("analytics.view")
@require_POST
def sync_audience_now(request):
    from .tasks import sync_audience_task

    n = 0
    for acc in SocialAccount.objects.filter(company=request.company, status=SocialAccount.STATUS_CONNECTED):
        try:
            sync_audience_task.delay(acc.pk)
        except Exception:  # noqa: BLE001
            sync_audience_task(acc.pk)
        n += 1
    messages.info(request, "Atualizando o público. Em alguns instantes os dados aparecem aqui." if n
                  else "Nenhuma conta conectada.")
    return redirect(request.POST.get("next") or "analytics:report")


@company_required("analytics.view")
@require_POST
def sync_now(request):
    from .tasks import quick_sync_company, sync_one_account

    try:
        quick_sync_company.delay(request.company.pk)
    except Exception:  # noqa: BLE001
        quick_sync_company(request.company.pk)
    n = 0
    for acc in SocialAccount.objects.filter(company=request.company, status=SocialAccount.STATUS_CONNECTED):
        try:
            sync_one_account.delay(acc.pk)
        except Exception:  # noqa: BLE001 — sem fila, executa direto
            sync_one_account(acc.pk)
        n += 1
    messages.info(request, f"Sincronização iniciada para {n} conta(s)." if n else "Nenhuma conta conectada.")
    return redirect(request.POST.get("next") or "analytics:report")
