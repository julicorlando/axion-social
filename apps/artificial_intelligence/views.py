from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.companies.mixins import company_required
from apps.companies.roles import user_can

from . import services
from .models import PROVIDERS, AIGeneration, AIProviderConfig, AIUsage


class CaptionForm(forms.Form):
    topic = forms.CharField(label="Sobre o que é a publicação?", widget=forms.Textarea(attrs={"rows": 3}))
    objective = forms.ChoiceField(label="Objetivo", choices=[("engajamento", "Engajamento"), ("vendas", "Vendas"),
                                                             ("autoridade", "Autoridade"), ("informar", "Informar"),
                                                             ("lançamento", "Lançamento")])
    tone = forms.CharField(label="Tom (opcional)", required=False)
    post_type = forms.ChoiceField(label="Formato", choices=[("post de imagem", "Imagem"), ("carrossel", "Carrossel"),
                                                            ("reels", "Reels"), ("story", "Story")])
    cta = forms.CharField(label="Chamada para ação (opcional)", required=False)
    hashtags = forms.IntegerField(label="Quantidade de hashtags", min_value=0, max_value=30, initial=10)


class ProviderForm(forms.ModelForm):
    class Meta:
        model = AIProviderConfig
        fields = ["provider", "model", "api_key", "base_url", "is_active", "is_default"]
        widgets = {"api_key": forms.PasswordInput(render_value=False)}
        help_texts = {"model": "Use o identificador de modelo informado na documentação do provedor."}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["api_key"].required = False


@company_required("ai.use")
def hub(request):
    return render(request, "ai/hub.html", {
        "provider": services.get_provider(request.company), "credits": services.credits_left(request.company, request.user),
        "recent": AIGeneration.objects.filter(company=request.company)[:10],
    })


@company_required("ai.use")
def caption_generator(request):
    form = CaptionForm(request.POST or None)
    result = None
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            text = services.run(request.company, request.user, "legenda",
                                services.caption_prompt(d["topic"], d["objective"], d["tone"], d["post_type"],
                                                        d["cta"], d["hashtags"]))
            caption, tags = services.split_hashtags(text)
            result = {"caption": caption, "hashtags": tags}
        except services.AIUnavailable:
            messages.error(request, "Verifique os créditos disponíveis ou tente novamente mais tarde.")
    return render(request, "ai/caption.html", {"form": form, "result": result,
                                               "provider": services.get_provider(request.company)})


@company_required("ai.use")
def monthly_plan(request):
    result = None
    if request.method == "POST":
        goal = request.POST.get("goal", "").strip()
        freq = request.POST.get("freq", "3")
        if goal:
            try:
                result = services.run(request.company, request.user, "planejamento_mensal",
                                       f"Monte um planejamento editorial de 4 semanas para o Instagram com {freq} "
                                       f"publicações por semana. Objetivo: {goal}. Para cada publicação informe: "
                                       "semana, dia sugerido, formato, tema e ideia de legenda em uma frase. "
                                       "Considere datas comemorativas brasileiras do período.", max_tokens=2500)
            except services.AIUnavailable:
                messages.error(request, "Verifique os créditos disponíveis ou tente novamente mais tarde.")
    return render(request, "ai/monthly_plan.html", {"result": result})


@company_required()
def providers(request):
    if not user_can(request, "ai.configure"):
        raise PermissionDenied
    form = ProviderForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cfg = form.save(commit=False)
        cfg.company = request.company
        if cfg.is_default:
            AIProviderConfig.objects.filter(company=request.company).update(is_default=False)
        cfg.save()
        messages.success(request, "Provedor de IA salvo.")
        return redirect("ai:providers")
    return render(request, "ai/providers.html", {
        "form": form, "items": AIProviderConfig.objects.filter(company=request.company),
        "global_items": AIProviderConfig.objects.filter(company__isnull=True) if request.user.is_master else [],
        "choices": PROVIDERS,
    })


@company_required()
@require_POST
def provider_delete(request, pk):
    if not user_can(request, "ai.configure"):
        raise PermissionDenied
    get_object_or_404(AIProviderConfig, pk=pk, company=request.company).delete()
    messages.success(request, "Provedor removido.")
    return redirect("ai:providers")


@company_required()
def usage(request):
    if not request.user.is_master:
        raise PermissionDenied
    rows = (AIUsage.objects.values("company__trade_name", "provider", "model")
            .annotate(calls=Count("id"), tin=Sum("input_tokens"), tout=Sum("output_tokens")).order_by("-calls"))
    return render(request, "ai/usage.html", {"rows": rows})
