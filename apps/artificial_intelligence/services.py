from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .models import AIGeneration, AIProviderConfig, AIUsage, CreditLimit
from .providers import AIProviderError, generate

SYSTEM_BASE = (
    "Você é o Axion AI, especialista em marketing digital e redes sociais no Brasil. "
    "Escreva sempre em português do Brasil, com linguagem natural, sem inventar dados, preços, "
    "depoimentos ou números que não foram informados."
)


class AIUnavailable(Exception):
    pass


def get_providers(company):
    """Provedores ativos em ordem de preferência: os da empresa, depois os globais (ex.: Ollama local)."""
    return list(AIProviderConfig.objects.filter(is_active=True).filter(Q(company=company) | Q(company__isnull=True))
                .order_by(F("company").asc(nulls_last=True), "-is_default", "id"))


def get_provider(company):
    providers = get_providers(company)
    return providers[0] if providers else None


def month_usage(company):
    start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return AIUsage.objects.filter(company=company, created_at__gte=start, success=True, counts_for_quota=True)


def credits_left(company, user=None):
    if user and user.is_master:
        return None
    usage = month_usage(company)
    balances = []
    if company.plan:
        balances.append(company.plan.ai_monthly_credits - usage.count())
    if user:
        limit = CreditLimit.objects.filter(membership__company=company, membership__user=user).first()
        if limit is not None:
            balances.append(limit.monthly - usage.filter(user=user).count())
    return max(min(balances), 0) if balances else None


def brand_context(company):
    parts = [f"Empresa: {company.trade_name}."]
    if company.segment:
        parts.append(f"Segmento: {company.segment}.")
    if company.brand_voice:
        parts.append(f"Tom de voz da marca: {company.brand_voice}")
    return " ".join(parts)


def run(company, user, feature, prompt, max_tokens=1200, checkpoint=None, finalize=None):
    providers = get_providers(company)
    if not providers:
        raise AIUnavailable("Nenhum provedor de IA configurado. Configure em Configurações › Integrações de IA.")
    left = credits_left(company, user)
    if left is not None and left <= 0:
        raise AIUnavailable("Créditos de IA do mês esgotados.")
    system = SYSTEM_BASE + " " + brand_context(company)
    errors = []
    for config in providers:  # se um provedor falhar, tenta o próximo
        try:
            if checkpoint:
                checkpoint()
                result = generate(config, system, prompt, max_tokens, checkpoint=checkpoint)
                checkpoint()
            else:
                result = generate(config, system, prompt, max_tokens)
        except AIProviderError as exc:
            AIUsage.objects.create(company=company, user=user, provider=config.provider, model=config.model,
                                   feature=feature, success=False, error=str(exc)[:1000])
            errors.append(f"{config.get_provider_display()}: {exc}")
            continue
        if not result.text.strip():
            errors.append(f"{config.get_provider_display()}: resposta vazia")
            continue
        with transaction.atomic():
            locked = type(company).objects.select_for_update().get(pk=company.pk)
            if credits_left(locked, user) == 0:
                raise AIUnavailable("Créditos esgotados.")
            output = finalize(result.text) if finalize else result.text
            AIUsage.objects.create(company=company, user=user, provider=config.provider, model=config.model,
                                   feature=feature, counts_for_quota=not (user and user.is_master),
                                   input_tokens=result.input_tokens, output_tokens=result.output_tokens)
            AIGeneration.objects.create(company=company, user=user, feature=feature, prompt=prompt[:5000], output=output)
        return output
    raise AIUnavailable(" | ".join(errors))


def caption_prompt(topic, objective, tone, post_type, cta, n_hashtags):
    return (
        f"Crie uma legenda para Instagram ({post_type}).\nTema: {topic}\nObjetivo: {objective or 'engajamento'}\n"
        f"Tom: {tone or 'o tom de voz da marca'}\nChamada para ação: {cta or 'adequada ao objetivo'}\n"
        f"Inclua no final {n_hashtags} hashtags relevantes em português, numa linha separada começando por 'HASHTAGS:'.\n"
        "Máximo de 1.800 caracteres. Use quebras de linha e no máximo 3 emojis."
    )


def split_hashtags(text):
    if "HASHTAGS:" in text:
        body, tags = text.rsplit("HASHTAGS:", 1)
        return body.strip(), tags.strip()
    return text.strip(), ""
