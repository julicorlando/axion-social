"""Agentes de texto: Espião, Estrategista e Copywriter (usam a IA configurada e a ficha do negócio)."""
import json
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.artificial_intelligence import services as ai
from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError, request
from apps.social_accounts.models import SocialAccount

from .models import BusinessBrief

logger = logging.getLogger(__name__)
SPY_FIELDS = ("business_discovery.username({u}){{username,followers_count,media.limit(40){{id,like_count,"
              "comments_count,timestamp,permalink,media_type,media_product_type,caption,thumbnail_url,media_url}}}}")


class TeamError(Exception):
    pass


def general_brief(company):
    brief, _ = BusinessBrief.objects.get_or_create(company=company, social_account=None)
    return brief


def account_brief(company, account):
    """Ficha própria da conta (None se ainda não foi preenchida)."""
    if account is None:
        return None
    b = BusinessBrief.objects.filter(company=company, social_account=account).first()
    return b if b and b.answered else None


def brief_of(company, account=None):
    """Ficha que vale para a conta: a dela, se preenchida; senão a geral da empresa."""
    return account_brief(company, account) or general_brief(company)


def _json(text):
    """Extrai o primeiro objeto/lista JSON da resposta da IA."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise TeamError("A IA respondeu num formato inesperado. Tente de novo.")


def ask(company, user, feature, prompt, max_tokens=1800, account=None):
    brief = brief_of(company, account).as_prompt()
    try:
        out = ai.run(company, user, feature, f"{brief}\n\n{prompt}" if brief else prompt, max_tokens=max_tokens)
    except ai.AIUnavailable as exc:
        raise TeamError(str(exc)) from exc
    return _json(out)


# Tráfego -----------------------------------------------------------------------

def traffic_plan(campaign):
    """Sugestão do agente Tráfego para impulsionar as peças publicadas (você confirma na tela da Meta)."""
    goal = f"{campaign.goal} {campaign.title}".lower()
    if any(w in goal for w in ("seguidor", "perfil", "visita")):
        objective = "OUTCOME_TRAFFIC"
    elif any(w in goal for w in ("alcance", "conhec", "divulg", "região", "regiao", "inaugura")):
        objective = "OUTCOME_AWARENESS"
    else:
        objective = "OUTCOME_ENGAGEMENT"
    return {"objective": objective, "daily_budget": 15, "days": 7, "city": campaign.company.city or ""}


# Espião ------------------------------------------------------------------------

def _account(campaign):
    acc = campaign.social_account or SocialAccount.objects.filter(
        company=campaign.company, status=SocialAccount.STATUS_CONNECTED).first()
    if acc is None:
        raise TeamError("Conecte uma conta do Instagram para o Espião estudar os concorrentes.")
    return acc


def find_champions(campaign, limit=12, days=120):
    """Posts com mais interações dos concorrentes cadastrados (Business Discovery) + YouTube, se configurado."""
    from apps.growth.models import Competitor

    acc = _account(campaign)
    client = GraphClient.for_account(acc)
    since = timezone.now() - timedelta(days=days)
    found, errors = [], []
    qs = Competitor.objects.filter(company=campaign.company)
    if campaign.social_account_id:
        qs = qs.filter(Q(social_account=campaign.social_account) | Q(social_account__isnull=True))
    competitors = list(qs[:15])
    for comp in competitors:
        try:
            data = client.get(acc.external_id, fields=SPY_FIELDS.format(u=comp.username.strip().lstrip("@").lower()))
        except (MetaAPIError, MetaTimeoutError) as exc:
            errors.append(f"@{comp.username}: {str(exc)[:80]}")
            continue
        bd = data.get("business_discovery") or {}
        followers = bd.get("followers_count") or 0
        for m in (bd.get("media") or {}).get("data", []):
            dt = parse_datetime((m.get("timestamp") or "").replace("+0000", "+00:00"))
            if dt and dt < since:
                continue
            eng = (m.get("like_count") or 0) + 2 * (m.get("comments_count") or 0)
            found.append({
                "source": "instagram", "account": f"@{bd.get('username') or comp.username}", "followers": followers,
                "permalink": m.get("permalink"), "type": m.get("media_product_type") or m.get("media_type"),
                "likes": m.get("like_count"), "comments": m.get("comments_count"), "engagement": eng,
                "rate": round(eng * 100 / followers, 2) if followers else None,
                "caption": (m.get("caption") or "")[:300], "date": (dt.date().isoformat() if dt else ""),
                "image": m.get("thumbnail_url") or (m.get("media_url") if m.get("media_type") != "VIDEO" else ""),
            })
    found += youtube_champions(campaign)
    found.sort(key=lambda x: (x.get("rate") or 0, x.get("engagement") or 0), reverse=True)
    top = found[:limit]
    if top:
        top[0]["champion"] = True
    campaign.champions = top
    campaign.last_error = ("Sem concorrentes cadastrados: cadastre em Central estratégica › Concorrentes."
                           if not competitors and not top else "; ".join(errors)[:500])
    campaign.save(update_fields=["champions", "last_error", "updated_at"])
    return top


def youtube_champions(campaign, limit=6):
    key = getattr(settings, "YOUTUBE_API_KEY", "")
    if not key:
        return []
    brief = brief_of(campaign.company, campaign.social_account)
    query = " ".join(filter(None, [(brief.sells or campaign.goal)[:60], campaign.company.city]))
    try:
        res = request("GET", "https://www.googleapis.com/youtube/v3/search", params={
            "part": "snippet", "q": query, "type": "video", "videoDuration": "short", "order": "viewCount",
            "regionCode": "BR", "relevanceLanguage": "pt", "maxResults": limit, "key": key,
            "publishedAfter": (timezone.now() - timedelta(days=180)).strftime("%Y-%m-%dT%H:%M:%SZ")})
        ids = [i["id"]["videoId"] for i in res.get("items", []) if i.get("id", {}).get("videoId")]
        if not ids:
            return []
        stats = request("GET", "https://www.googleapis.com/youtube/v3/videos", params={
            "part": "statistics,snippet", "id": ",".join(ids), "key": key})
    except Exception as exc:  # noqa: BLE001 — YouTube é opcional
        logger.info("YouTube indisponível: %s", exc)
        return []
    out = []
    for v in stats.get("items", []):
        st, sn = v.get("statistics", {}), v.get("snippet", {})
        views = int(st.get("viewCount", 0) or 0)
        out.append({"source": "youtube", "account": sn.get("channelTitle", ""), "followers": None,
                    "permalink": f"https://www.youtube.com/shorts/{v['id']}", "type": "SHORTS",
                    "likes": int(st.get("likeCount", 0) or 0), "comments": int(st.get("commentCount", 0) or 0),
                    "views": views, "engagement": views // 100, "rate": None, "caption": sn.get("title", "")[:300],
                    "date": (sn.get("publishedAt") or "")[:10],
                    "image": (sn.get("thumbnails", {}).get("high") or {}).get("url", "")})
    return out


def study_champions(campaign, user):
    """O Espião explica por que os campeões funcionaram."""
    if not campaign.champions:
        return ""
    sample = [{k: c.get(k) for k in ("account", "type", "likes", "comments", "rate", "caption")}
              for c in campaign.champions[:8]]
    data = ask(campaign.company, user, "time_espiao", account=campaign.social_account,
               prompt=f"""Você é o Espião do time de marketing.
Estes são os posts com mais interações dos concorrentes (JSON): {json.dumps(sample, ensure_ascii=False)}
Objetivo da campanha: {campaign.goal}
Responda SOMENTE com JSON: {{"padroes": ["...até 5 padrões que se repetem nos campeões (gancho, formato, tema)"],
"o_que_copiar": "1 frase com a ideia a adaptar, sem copiar ninguém"}}""", max_tokens=700)
    lines = [f"• {p}" for p in data.get("padroes", [])[:5]]
    if data.get("o_que_copiar"):
        lines.append(f"Ideia para adaptar: {data['o_que_copiar']}")
    campaign.research = "\n".join(lines)
    campaign.save(update_fields=["research", "updated_at"])
    return campaign.research


# Estrategista ---------------------------------------------------------------

def plan_strategy(campaign):
    """Melhores horários (do histórico da conta) para as peças da campanha."""
    from apps.growth.besttime import next_slots

    slots = next_slots(campaign.company, 4, account=campaign.social_account)
    champ = next((c for c in campaign.champions if c.get("champion")), None)
    fmt = (champ or {}).get("type") or "REELS"
    campaign.strategy = {"slots": [s.isoformat() for s in slots],
                         "main_format": "Reels" if "REEL" in str(fmt).upper() or "VIDEO" in str(fmt).upper()
                         or "SHORT" in str(fmt).upper() else "Carrossel" if "CAROUSEL" in str(fmt).upper() else "Post"}
    campaign.save(update_fields=["strategy", "updated_at"])
    return campaign.strategy


# Copywriter -----------------------------------------------------------------

def write_hooks(campaign, user):
    data = ask(campaign.company, user, "time_ganchos", account=campaign.social_account,
               prompt=f"""Você é o Copywriter do time de marketing.
Campanha: {campaign.title}. Objetivo: {campaign.goal}
{('O que os posts campeões ensinam:' + chr(10) + campaign.research) if campaign.research else ''}
Crie 3 começos (ganchos) diferentes para os primeiros 3 segundos de um Reels, no jeito de falar da marca.
Cada um com no máximo 9 palavras, sem promessas proibidas e sem inventar preços.
Responda SOMENTE com JSON: {{"ganchos": ["...", "...", "..."]}}""", max_tokens=400)
    hooks = [str(h).strip().strip('"') for h in data.get("ganchos", []) if str(h).strip()][:3]
    if len(hooks) < 3:
        raise TeamError("A IA não devolveu os 3 começos. Tente de novo.")
    campaign.hooks, campaign.chosen_hook = hooks, None
    campaign.stage = campaign.Stage.ROTEIRO
    campaign.save(update_fields=["hooks", "chosen_hook", "stage", "updated_at"])
    return hooks


def write_package(campaign, user):
    """Roteiro + legenda + carrossel + página + anúncio + e-mail a partir do começo escolhido."""
    company = campaign.company
    contact = company.whatsapp or company.phone or company.website or ""
    data = ask(company, user, "time_roteiro", account=campaign.social_account,
               prompt=f"""Você é o Copywriter do time de marketing.
Campanha: {campaign.title}. Objetivo: {campaign.goal}
Começo escolhido (use exatamente como primeira cena): "{campaign.hook}"
Contato para a chamada final: {contact or 'direct do Instagram'}
Escreva todo o material no jeito de falar da marca, sem inventar preços, números, depoimentos ou promessas.
Responda SOMENTE com JSON neste formato:
{{"roteiro": [{{"tela": "texto curto na tela (até 7 palavras)", "narracao": "fala da cena (1 frase)"}}],
"legenda": "legenda do Reels com chamada para ação (até 600 caracteres)",
"hashtags": "#tag1 #tag2 ... (8 a 12, incluindo locais)",
"carrossel": [{{"titulo": "...", "texto": "..."}}],
"pagina": {{"titulo": "...", "subtitulo": "...", "beneficios": ["...", "...", "..."], "chamada": "texto do botão"}},
"anuncio": {{"titulo": "até 40 caracteres", "texto": "até 125 caracteres", "chamada": "Saiba mais|Enviar mensagem|Agendar"}},
"email": {{"assunto": "...", "texto": "e-mail curto em 3 parágrafos"}}}}
O roteiro deve ter de 5 a 7 cenas (Reels de 20 a 35 segundos) e terminar com a chamada para ação.
O carrossel deve ter de 5 a 7 slides: o primeiro é a capa com o começo escolhido, o último é a chamada.""",
               max_tokens=2600)
    scenes = [s for s in data.get("roteiro", []) if isinstance(s, dict) and (s.get("tela") or s.get("narracao"))]
    if len(scenes) < 3:
        raise TeamError("O roteiro veio incompleto. Tente de novo.")
    data["roteiro"] = scenes[:8]
    data["carrossel"] = [s for s in data.get("carrossel", []) if isinstance(s, dict)][:8]
    campaign.texts = data
    campaign.stage = campaign.Stage.PRODUCAO
    campaign.save(update_fields=["texts", "stage", "updated_at"])
    return data


def suggest_reply(company, user, comment_text, username="", account=None):
    """Agente Comercial: resposta curta para um comentário, levando ao direct/WhatsApp.

    Sem ``comment_text`` (provedor externo: o texto do cliente não sai do servidor), escreve um agradecimento.
    """
    if comment_text:
        context = f'Comentário de @{username or "cliente"}: "{comment_text}"'
        task = ("Escreva uma resposta pública curta (até 220 caracteres), simpática, no jeito da marca, que ajude a "
                "pessoa e convide para continuar no direct ou WhatsApp quando fizer sentido.")
    else:
        context = "Uma pessoa comentou em um post da marca."
        task = ("Escreva um agradecimento público curto (até 160 caracteres), no jeito da marca, convidando para "
                "chamar no direct se quiser saber mais.")
    data = ask(company, user, "time_comercial", account=account, prompt=f"""Você é o Comercial do time de marketing.
{context}
{task} Não invente preços nem prazos.
Responda SOMENTE com JSON: {{"resposta": "..."}}""", max_tokens=300)
    return (data.get("resposta") or "").strip()
