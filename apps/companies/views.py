from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.audit.services import log_action
from apps.core.utils import absolute_url

from .forms import BrandForm, CompanyInfoForm, InviteForm, MasterCompanyForm, MembershipRoleForm
from .middleware import SESSION_KEY
from .mixins import company_required
from .models import Company, Invitation, Membership


@login_required
@require_POST
def switch_company(request):
    try:
        cid = int(request.POST.get("company_id", 0))
    except ValueError:
        cid = 0
    if any(c.id == cid for c in request.user_companies):
        request.session[SESSION_KEY] = cid
    else:
        messages.error(request, "Empresa não disponível para você.")
    return redirect(request.POST.get("next") or "dashboard:home")


@login_required
def no_company(request):
    if request.company:
        return redirect("dashboard:home")
    if hasattr(request.user, "link_profile"):
        return redirect("links:panel")  # conta só do Link na bio público
    return render(request, "companies/no_company.html")


@login_required
def suspended(request):
    return render(request, "companies/suspended.html", {"company": request.company})


@company_required()
def my_company(request):
    can_edit = request.user.is_master or (request.membership and request.membership.role == "ADMINISTRADOR")
    form = CompanyInfoForm(request.POST or None, instance=request.company)
    if request.method == "POST":
        if not can_edit:
            messages.error(request, "Apenas administradores podem alterar os dados da empresa.")
            return redirect("companies:mine")
        if form.is_valid():
            form.save()
            log_action("company.updated", request=request, obj=request.company)
            messages.success(request, "Dados da empresa atualizados.")
            return redirect("companies:mine")
    return render(request, "companies/my_company.html", {"form": form, "can_edit": can_edit})


@company_required("brand.manage")
def brand(request):
    form = BrandForm(request.POST or None, request.FILES or None, instance=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action("company.brand_updated", request=request, obj=request.company)
        messages.success(request, "Identidade visual salva.")
        return redirect("companies:brand")
    return render(request, "companies/brand.html", {"form": form})


@company_required("team.manage")
def team(request):
    company = request.company
    form = InviteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].lower()
        if Membership.objects.filter(company=company, user__email__iexact=email, is_active=True).exists():
            messages.warning(request, "Este usuário já faz parte da equipe.")
        else:
            limit = company.plan.max_users if company.plan else None
            if limit and Membership.objects.filter(company=company, is_active=True).count() >= limit:
                messages.error(request, f"O plano atual permite até {limit} usuários.")
                return redirect("companies:team")
            inv, token = Invitation.create(company, email, form.cleaned_data["role"], request.user)
            link = absolute_url(reverse("accounts:accept_invitation", args=[token]))
            send_mail(f"Convite para {company} no Axion Social",
                      f"Você foi convidado(a) por {request.user} para participar de {company} no Axion Social.\n\n"
                      f"Aceite o convite: {link}\n\nO convite expira em 7 dias.",
                      settings.DEFAULT_FROM_EMAIL, [email], fail_silently=True)
            log_action("team.invited", request=request, obj=inv, data={"email": email, "role": inv.role})
            messages.success(request, f"Convite enviado para {email}.")
            if settings.DEBUG:
                messages.info(request, f"[DEBUG] Link do convite: {link}")
        return redirect("companies:team")
    members = Membership.objects.filter(company=company).select_related("user").order_by("user__full_name")
    invites = Invitation.objects.filter(company=company, accepted_at__isnull=True)
    return render(request, "companies/team.html", {"form": form, "members": members, "invites": invites})


@company_required("team.manage")
def member_edit(request, pk):
    m = get_object_or_404(Membership, pk=pk, company=request.company)
    form = MembershipRoleForm(request.POST or None, instance=m)
    if request.method == "POST" and form.is_valid():
        if m.user_id == request.user.id and (form.cleaned_data["role"] != "ADMINISTRADOR"
                                             or not form.cleaned_data["is_active"]):
            messages.error(request, "Você não pode remover seu próprio acesso de administrador.")
            return redirect("companies:team")
        form.save()
        log_action("team.member_updated", request=request, obj=m, data={"role": m.role, "active": m.is_active})
        messages.success(request, "Membro atualizado.")
        return redirect("companies:team")
    return render(request, "companies/member_edit.html", {"form": form, "member": m})


@company_required("team.manage")
@require_POST
def invite_cancel(request, pk):
    get_object_or_404(Invitation, pk=pk, company=request.company, accepted_at__isnull=True).delete()
    messages.success(request, "Convite cancelado.")
    return redirect("companies:team")


# Administração MASTER --------------------------------------------------------

def _master(view):
    from functools import wraps

    from django.core.exceptions import PermissionDenied

    @wraps(view)
    @login_required
    def wrapper(request, *a, **kw):
        if not request.user.is_master:
            raise PermissionDenied
        return view(request, *a, **kw)

    return wrapper


@_master
def master_companies(request):
    q = request.GET.get("q", "")
    companies = Company.objects.select_related("plan").order_by("trade_name")
    if q:
        companies = companies.filter(trade_name__icontains=q)
    return render(request, "companies/master_list.html", {"companies": companies, "q": q})


@_master
def master_company_form(request, pk=None):
    obj = get_object_or_404(Company, pk=pk) if pk else None
    form = MasterCompanyForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        company = form.save()
        log_action("master.company_saved", request=request, company=company, obj=company)
        messages.success(request, "Empresa salva.")
        return redirect("companies:master_list")
    return render(request, "companies/master_form.html", {"form": form, "obj": obj})


@_master
@require_POST
def master_company_status(request, pk, action):
    from django.http import Http404

    if action not in ("suspender", "reativar"):
        raise Http404
    company = get_object_or_404(Company, pk=pk)
    company.status = Company.STATUS_SUSPENDED if action == "suspender" else Company.STATUS_ACTIVE
    company.save(update_fields=["status", "updated_at"])
    log_action(f"master.company_{action}", request=request, company=company, obj=company)
    messages.success(request, f"Empresa {company} {'suspensa' if action == 'suspender' else 'reativada'}.")
    return redirect("companies:master_list")


def _purge_view(request, company, *, back, is_master=False):
    from django.contrib.auth import logout

    from . import deletion

    info = deletion.preview(company)
    error = ""
    if request.method == "POST":
        typed_name = (request.POST.get("name") or "").strip().casefold()
        if request.POST.get("confirm") != "EXCLUIR" or typed_name != str(company).strip().casefold():
            error = "Digite o nome da empresa e a palavra EXCLUIR exatamente como pedido."
        else:
            user = request.user
            self_deleted = not user.is_master and user.memberships.count() == 1
            record = deletion.purge_company(company, requested_by=user, reason=request.POST.get("reason", ""))
            if self_deleted:
                logout(request)
            messages.success(request, f"{record.company_name} e todos os dados foram excluídos definitivamente.")
            if is_master:
                return redirect("companies:master_list")
            return redirect("core:landing") if self_deleted else redirect("companies:none")
    return render(request, "companies/delete.html", {"company": company, "info": info, "error": error,
                                                     "back": back, "is_master": is_master})


@company_required()
def delete_my_company(request):
    if not (request.user.is_master or (request.membership and request.membership.role == "ADMINISTRADOR")):
        raise PermissionDenied("Apenas administradores podem excluir a empresa.")
    return _purge_view(request, request.company, back="companies:mine")


@_master
def master_company_delete(request, pk):
    return _purge_view(request, get_object_or_404(Company, pk=pk), back="companies:master_list", is_master=True)


@_master
def master_users(request):
    q = request.GET.get("q", "")
    users = User.objects.prefetch_related("memberships__company", "memberships__credit_limit").order_by("full_name")
    if q:
        users = users.filter(email__icontains=q) | users.filter(full_name__icontains=q)
    return render(request, "companies/master_users.html", {"users": users, "q": q})


@_master
def master_add_member(request, pk):
    company = get_object_or_404(Company, pk=pk)
    form = InviteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        inv, token = Invitation.create(company, form.cleaned_data["email"], form.cleaned_data["role"], request.user)
        link = absolute_url(reverse("accounts:accept_invitation", args=[token]))
        send_mail(f"Convite para {company} no Axion Social", f"Aceite o convite: {link}",
                  settings.DEFAULT_FROM_EMAIL, [inv.email], fail_silently=True)
        messages.success(request, f"Convite enviado para {inv.email}.")
        if settings.DEBUG:
            messages.info(request, f"[DEBUG] Link do convite: {link}")
        return redirect("companies:master_list")
    return render(request, "companies/master_invite.html", {"form": form, "company": company})


@cache_control(public=True, max_age=3600)
def public_logo(request, slug):
    """Logotipo da empresa para páginas públicas (link na bio, página de campanha).

    As mídias não são servidas por MEDIA_URL; o logo é a única peça de marca exposta, por empresa ativa.
    """
    import mimetypes

    from django.http import FileResponse, Http404

    from .models import Company

    company = Company.objects.filter(slug=slug).first()
    if company is None or not company.logo:
        raise Http404
    ctype = mimetypes.guess_type(company.logo.name)[0] or "image/png"
    if not ctype.startswith("image/"):
        raise Http404
    return FileResponse(company.logo.open("rb"), content_type=ctype)
