from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required
from apps.companies.roles import user_can
from apps.publications.models import PublicationStatus

from .forms import CampaignForm, IdeaForm
from .models import Campaign, ContentIdea


@company_required("campaign.view")
def campaign_list(request):
    qs = Campaign.objects.filter(company=request.company).annotate(
        total=Count("publications"),
        published=Count("publications", filter=Q(publications__status=PublicationStatus.PUBLICADO)),
        scheduled=Count("publications", filter=Q(publications__status=PublicationStatus.AGENDADO)),
    )
    return render(request, "campaigns/list.html", {"campaigns": qs, "can_manage": user_can(request, "campaign.manage")})


@company_required("campaign.manage")
def campaign_form(request, pk=None):
    obj = get_object_or_404(Campaign, pk=pk, company=request.company) if pk else None
    form = CampaignForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        if not c.pk:
            c.company = request.company
            c.created_by = request.user
        c.save()
        log_action("campaign.saved", request=request, obj=c)
        messages.success(request, "Campanha salva.")
        return redirect("campaigns:detail", pk=c.pk)
    return render(request, "campaigns/form.html", {"form": form, "obj": obj})


@company_required("campaign.view")
def campaign_detail(request, pk):
    c = get_object_or_404(Campaign, pk=pk, company=request.company)
    pubs = c.publications.all().order_by("scheduled_at")
    return render(request, "campaigns/detail.html", {"c": c, "pubs": pubs,
                                                     "can_manage": user_can(request, "campaign.manage")})


@company_required("campaign.manage")
@require_POST
def campaign_delete(request, pk):
    c = get_object_or_404(Campaign, pk=pk, company=request.company)
    c.delete()
    messages.success(request, "Campanha removida (as publicações foram mantidas).")
    return redirect("campaigns:list")


@company_required("publication.create")
def ideas(request):
    form = IdeaForm(request.POST or None, company=request.company)
    if request.method == "POST" and form.is_valid():
        idea = form.save(commit=False)
        idea.company = request.company
        idea.created_by = request.user
        idea.save()
        messages.success(request, "Ideia adicionada.")
        return redirect("campaigns:ideas")
    items = ContentIdea.objects.filter(company=request.company).select_related("campaign")
    return render(request, "campaigns/ideas.html", {"form": form, "ideas": items})


@company_required("publication.create")
@require_POST
def idea_toggle(request, pk):
    idea = get_object_or_404(ContentIdea, pk=pk, company=request.company)
    if request.POST.get("op") == "excluir":
        idea.delete()
    else:
        idea.used = not idea.used
        idea.save(update_fields=["used"])
    return redirect("campaigns:ideas")
