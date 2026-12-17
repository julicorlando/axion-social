"""Planejamento mensal com IA que já cria as publicações (com arte) na fila de aprovação."""
import json
import re

from django.utils import timezone

from apps.artificial_intelligence import services as ai
from apps.publications.models import PostType, Publication
from apps.social_accounts.models import SocialAccount

from . import besttime
from .content import create_post

FORMATS = {"feed": PostType.IMAGE, "imagem": PostType.IMAGE, "carrossel": PostType.CAROUSEL,
           "story": PostType.STORY, "stories": PostType.STORY}

PROMPT = """Crie {n} publicações para o Instagram da marca nas próximas 4 semanas.
Objetivo do mês: {goal}
Formatos permitidos: feed, carrossel, story.
Responda SOMENTE com um JSON válido (sem comentários, sem markdown) no formato:
[{{"formato": "carrossel", "tema": "...", "titulo_arte": "frase curta de até 7 palavras",
"destaque": "uma palavra do título para destacar", "texto_arte": "frase de apoio de até 18 palavras",
"slides": [{{"titulo": "...", "texto": "..."}}],
"legenda": "legenda completa em português com chamada para ação",
"hashtags": "#exemplo #exemplo2"}}]
"slides" só existe para carrossel (3 a 5 dicas). Não invente números, preços ou resultados."""


class PlanError(Exception):
    pass


def parse_plan(text):
    text = re.sub(r"```(?:json)?", "", text or "")
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        raise PlanError("A IA não retornou um plano no formato esperado. Tente novamente.")
    try:
        items = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise PlanError("A IA retornou um JSON inválido. Tente novamente ou use outro provedor.") from exc
    return [i for i in items if isinstance(i, dict) and (i.get("titulo_arte") or i.get("tema"))]


def generate(company, user, goal, per_week=3, niche="geral"):
    n = max(1, min(int(per_week), 7)) * 4
    from .strategy import performance

    account = SocialAccount.objects.filter(company=company, status=SocialAccount.STATUS_CONNECTED).first()
    formats = performance(account, timezone.now())[1] if account else []
    context = ("\nDesempenho agregado recente (formato, quantidade de posts, média de interações): "
               + json.dumps(formats, ensure_ascii=False) + ". Use como referência, sem prometer resultados."
               if formats else "\nSem métricas suficientes: sugira uma variedade de formatos para testar.")
    result = ai.run(company, user, "planejamento_mensal_posts", PROMPT.format(n=n, goal=goal) + context,
                    max_tokens=3500)
    items = parse_plan(result.text if hasattr(result, "text") else str(result))
    if not items:
        raise PlanError("O plano veio vazio. Tente detalhar melhor o objetivo.")
    occupied = Publication.objects.filter(company=company, scheduled_at__gt=timezone.now()).exclude(
        status__in=["CANCELADO", "FALHOU", "PUBLICADO"]).values_list("scheduled_at", flat=True)
    slots = besttime.next_slots(company, len(items), account=account, exclude=list(occupied))
    created = []
    for item, when in zip(items, slots, strict=False):
        fmt = FORMATS.get(str(item.get("formato", "feed")).lower().strip(), PostType.IMAGE)
        title = (item.get("titulo_arte") or item.get("tema") or "Publicação")[:90]
        cover = {"titulo": title, "destaque": item.get("destaque", ""), "texto": item.get("texto_arte", "")[:180],
                 "visual": (item.get("destaque") or "").upper()[:10]}
        slides = [cover]
        if fmt == PostType.CAROUSEL:
            for s in (item.get("slides") or [])[:5]:
                if isinstance(s, dict) and s.get("titulo"):
                    slides.append({"titulo": s["titulo"][:90], "texto": (s.get("texto") or "")[:200]})
        created.append(create_post(company, user, title=f"[Plano] {item.get('tema') or title}"[:150],
                                   post_type=fmt, slides=slides, caption=item.get("legenda", ""),
                                   hashtags=item.get("hashtags", ""), scheduled_at=when, niche=niche,
                                   source="planejamento_ia"))
    return created
