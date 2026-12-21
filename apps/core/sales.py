import re
import secrets

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.growth.audit import compute, diagnose
from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.links.models import LinksSettings
from apps.social_accounts.models import SocialAccount

from .models import ProfileConsultation, SalesLead
from .utils import client_ip, user_agent

DAY = 86400
STATES = {"novo": "Novo", "contato": "Em contato", "cliente": "Contratou", "encerrado": "Encerrado"}
FIELDS = ("business_discovery.username({u}){{username,biography,website,followers_count,media_count,"
          "media.limit(50){{caption,like_count,comments_count,timestamp,media_type}}}}")


class Interest(forms.ModelForm):
    name = forms.CharField(label="Nome", max_length=100)
    email = forms.EmailField(label="E-mail", max_length=254)
    phone = forms.RegexField(r"^[0-9()+ .-]{8,24}$", label="WhatsApp com DDD (opcional)", required=False)
    instagram = forms.RegexField(r"^@?[a-zA-Z0-9._]{1,30}$", label="Instagram (opcional)", required=False)
    consent = forms.BooleanField(label="Autorizo a Axion a guardar meus dados e entrar em contato sobre a contratação.")

    def clean_instagram(self):
        return self.cleaned_data["instagram"].lstrip("@").lower()

    class Meta:
        model = SalesLead
        fields = ["name", "email", "phone", "instagram"]


def digest(value):
    return salted_hmac("axion.public", value, algorithm="sha256").hexdigest()


def limited(key, limit, ttl):
    cache.add(key, 0, ttl)
    return cache.incr(key) > limit


def evaluate(username):
    key = "public-profile:" + digest(username)
    existing = cache.get(key)
    if existing:
        return existing
    if limited("public-graph-budget", 40, 3600):
        return None
    account = SocialAccount.objects.filter(pk=1, username__iexact="applannerbr",
                                           status=SocialAccount.STATUS_CONNECTED).first()
    if not account or not account.is_usable:
        return None
    data = GraphClient.for_account(account).get(account.external_id, fields=FIELDS.format(u=username))
    profile = data.get("business_discovery")
    if not profile or str(profile.get("username", "")).lower() != username:
        return None
    m = compute(profile)
    findings, score = diagnose(m)
    result = {"name": username, "score": score, "sample": m["analyzed"], "followers": m["followers"],
              "posts": m["posts_30d"], "rate": m["engagement_rate"],
              "tips": sorted(findings, key=lambda item: item["severity"] == "ok")[:2]}
    cache.set(key, result, 1800)
    return result


def record_consultation(request, name, device, ip, report):
    rec = ProfileConsultation(username=name[:30], ok=bool(report), device=device_type(request),
                              browser_id=device[:12], network_id=ip[:12])
    if report:
        rec.score, rec.followers = report.get("score"), report.get("followers")
        rec.posts_30d, rec.engagement_rate = report.get("posts"), report.get("rate")
    rec.save()
    return rec


def device_type(request):
    ua = user_agent(request)
    os = next((x for x in ("Android", "iPhone", "iPad", "Windows", "Macintosh", "Linux") if x in ua), "Outro")
    browser = next((x for x in ("Edg", "Firefox", "Chrome", "Safari") if x in ua), "Outro")
    return os + " · " + browser


@never_cache
@require_http_methods(["GET", "POST"])
def index(request):
    if request.user.is_authenticated and request.path == "/":
        return redirect("dashboard:home")
    visitor = request.get_signed_cookie("axion_trial", default="", salt="trial", max_age=DAY)
    new_visitor = not visitor
    action = request.POST.get("action")
    name = request.POST.get("profile", "").strip().lstrip("@").lower()[:64]
    form = Interest(request.POST if action == "interest" else None, initial={"instagram": name[:30]})
    ctx = {"links_price": LinksSettings.get().price_display, "form": form, "profile": name}
    if request.method == "POST":
        visitor = visitor or secrets.token_hex(16)
        device = digest(visitor)
        ip = digest(client_ip(request) or visitor)
        if action == "interest" and form.is_valid():
            if limited("lead-ip:" + ip, 12, 3600) or not cache.add("sales:" + digest(form.cleaned_data["email"].lower()), 1, 300):
                form.add_error(None, "Já recebemos uma solicitação recente. Aguarde alguns minutos.")
            else:
                lead = form.save(commit=False)
                lead.device = device_type(request)
                lead.visit = secrets.token_hex(16)
                lead.save()
                cache.set("visit:" + lead.visit, (device[:12], ip[:12]), DAY)
                ProfileConsultation.objects.filter(browser_id=device[:12], lead__isnull=True).update(lead=lead)
                ctx.update(sent=True, form=Interest())
        elif action == "trial":
            if not request.POST.get("agree") or ".." in name or not re.fullmatch(
                    r"[a-z0-9_](?:[a-z0-9_.]{0,28}[a-z0-9_])?", name):
                ctx["error"] = "Informe um @ válido e confirme as condições da consulta."
            elif limited("attempt:" + ip, 15, 3600):
                ctx["error"] = "Muitas tentativas nesta rede. Tente novamente mais tarde."
            else:
                key = "trial:" + device
                prior = cache.get(key)
                if prior and prior.get("name") == name:
                    ctx["report"] = prior
                elif prior or (not request.user.is_authenticated and cache.get("network:" + ip, 0) >= 5):
                    ctx["error"] = "Limite gratuito atingido. Volte em 24 horas ou solicite o plano completo."
                elif not cache.add("busy:" + device, 1, 90):
                    ctx["error"] = "Já existe uma consulta em andamento."
                else:
                    try:
                        try:
                            report = evaluate(name)
                        except (MetaAPIError, MetaTimeoutError, ValueError, TypeError):
                            report = None
                        record_consultation(request, name, device, ip, report)
                        if report:
                            cache.set(key, report, DAY)
                            limited("network:" + ip, 5, DAY)
                            cache.set("trial-device:" + device, (device_type(request), ip), DAY)
                            ctx["report"] = report
                        else:
                            ctx["error"] = "Não conseguimos avaliar agora. Confira se o perfil é profissional e público."
                    finally:
                        cache.delete("busy:" + device)
    response = render(request, "public/landing.html", ctx)
    if visitor and new_visitor:
        response.set_signed_cookie("axion_trial", visitor, salt="trial", max_age=DAY, httponly=True,
                                   secure=request.is_secure(), samesite="Lax")
    response["Referrer-Policy"] = "same-origin"
    return response


@login_required
@never_cache
def leads(request):
    if not request.user.is_master:
        raise PermissionDenied
    tab = "consultas" if request.GET.get("aba") == "consultas" else "contatos"
    if request.method == "POST":
        model = ProfileConsultation if request.POST.get("kind") == "consulta" else SalesLead
        obj = get_object_or_404(model, pk=request.POST.get("lead"))
        if request.POST.get("status") in STATES:
            obj.status = request.POST["status"]
            obj.save(update_fields=["status", "updated_at"])
        return redirect(request.get_full_path())
    status = request.GET.get("status")
    if tab == "consultas":
        qs = ProfileConsultation.objects.select_related("lead")
        if request.GET.get("q"):
            qs = qs.filter(username__icontains=request.GET["q"].strip().lstrip("@"))
    else:
        qs = SalesLead.objects.prefetch_related("consultations").order_by("-created_at")
    if status in STATES:
        qs = qs.filter(status=status)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    if tab == "contatos":
        for lead in page:
            lead.ids = cache.get("visit:" + lead.visit)
    counts = {"contatos": SalesLead.objects.count(), "consultas": ProfileConsultation.objects.count(),
              "perfis": ProfileConsultation.objects.values("username").distinct().count()}
    return render(request, "public/leads.html", {"page": page, "states": STATES, "status": status or "", "tab": tab,
                                                 "counts": counts, "q": request.GET.get("q", "")})
