from django.db.models import F, Q
from django.utils import timezone

from .models import AIGeneration, AIProviderConfig, AIUsage
from .providers import AIProviderError, generate

SYSTEM_BASE = (
    "Você é o Axion AI, especialista em marketing digital e redes sociais no Brasil. "
    "Escreva sempre em português do Brasil, com linguagem natural, sem inventar dados, preços, "
    "depoimentos ou números que não foram informados."
)


class AIUnavailable(Exception):
    pass


def get_provider(company):
    return (AIProviderConfig.objects.filter(is_active=True).filter(Q(company=company) | Q(company__isnull=True))
            .order_by(F("company").asc(nulls_last=True), "-is_default").first())


def credits_left(company):
    if not company.plan:
        return None
    start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = AIUsage.objects.filter(company=company, created_at__gte=start, success=True).count()
    return max(company.plan.ai_monthly_credits - used, 0)


def brand_context(company):
    parts = [f"Empresa: {company.trade_name}."]
    if company.segment:
        parts.append(f"Segmento: {company.segment}.")
    if company.brand_voice:
        parts.append(f"Tom de voz da marca: {company.brand_voice}")
    return " ".join(parts)


def run(company, user, feature, prompt, max_tokens=1200):
    config = get_provider(company)
    if not config:
        raise AIUnavailable("Nenhum provedor de IA configurado. Configure em Configurações › Integrações.")
    left = credits_left(company)
    if left is not None and left <= 0:
        raise AIUnavailable("Créditos de IA do mês esgotados.")
    system = SYSTEM_BASE + " " + brand_context(company)
    try:
        result = generate(config, system, prompt, max_tokens)
    except AIProviderError as exc:
        AIUsage.objects.create(company=company, user=user, provider=config.provider, model=config.model,
                               feature=feature, success=False, error=str(exc)[:1000])
        raise AIUnavailable(str(exc)) from exc
    AIUsage.objects.create(company=company, user=user, provider=config.provider, model=config.model, feature=feature,
                           input_tokens=result.input_tokens, output_tokens=result.output_tokens)
    AIGeneration.objects.create(company=company, user=user, feature=feature, prompt=prompt[:5000], output=result.text)
    return result.text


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
