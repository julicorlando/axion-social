"""Análise de perfil do Instagram para prospecção.

Dados públicos via Business Discovery (API oficial; só perfis comerciais/criador) + regras objetivas +
diagnóstico escrito pela IA configurada no sistema. As métricas exibidas vêm da API; referências de mercado
são sempre identificadas como referência.
"""
import json
import re
from collections import Counter
from datetime import timedelta
from statistics import mean, median

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.artificial_intelligence import services as ai
from apps.instagram.client import GraphClient, MetaAPIError, MetaTimeoutError
from apps.social_accounts.models import SocialAccount

from .models import ProfileAudit

FIELDS = ("business_discovery.username({u}){{username,name,biography,website,profile_picture_url,followers_count,"
          "follows_count,media_count,media.limit(50){{id,caption,like_count,comments_count,timestamp,media_type,"
          "media_product_type,media_url,thumbnail_url,permalink}}}}")
CTA_WORDS = ("agende", "agendar", "chame", "clique", "link", "whatsapp", "comente", "reserve", "peça", "compre",
             "garanta", "marque", "fale", "ligue", "orçamento", "direct", "dm", "saiba mais", "acesse", "salve",
             "compartilhe", "envie", "aproveite", "venha", "conheça", "inscreva")
CTA_RE = re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in CTA_WORDS) + r")(?!\w)", re.IGNORECASE)
FORMAT_LABELS = {"IMAGE": "Imagem", "CAROUSEL_ALBUM": "Carrossel", "VIDEO": "Vídeo/Reels", "REELS": "Vídeo/Reels"}
WEEKDAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
MATURE_HOURS = 48  # posts mais novos ainda estão acumulando curtidas e distorcem a média
CAPTION_BANDS = (("Curta (até 80 caracteres)", 0, 80), ("Média (80 a 300)", 80, 300), ("Longa (300+)", 300, 10 ** 6))
AREAS = (("Constância", 25), ("Engajamento", 25), ("Conteúdo", 20), ("Conversão", 15), ("Perfil", 15))


class AuditError(Exception):
    pass


def _dt(s):
    return parse_datetime((s or "").replace("+0000", "+00:00")) if s else None


def fetch_profile(company, username):
    acc = SocialAccount.objects.filter(company=company, status=SocialAccount.STATUS_CONNECTED).first()
    if not acc:
        raise AuditError("Conecte uma conta do Instagram em Redes sociais para usar a análise.")
    try:
        data = GraphClient.for_account(acc).get(acc.external_id, fields=FIELDS.format(u=username))
    except MetaTimeoutError:
        raise
    except MetaAPIError as exc:
        raise AuditError("Não foi possível ler o perfil. Ele precisa existir e ser uma conta comercial ou de "
                         "criador de conteúdo (contas pessoais não são acessíveis pela API oficial).") from exc
    bd = data.get("business_discovery")
    if not bd:
        raise AuditError("Perfil não encontrado.")
    return bd


def _fmt(m):
    if m.get("media_product_type") == "REELS":
        return "Vídeo/Reels"
    return FORMAT_LABELS.get(m.get("media_type", "IMAGE"), m.get("media_type") or "Imagem")


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return round(mean(vals), 1) if vals else None


def _best_slot(posts, key, labels=None, min_posts=2):
    """Dia/horário com maior engajamento médio (precisa de pelo menos 2 posts no grupo)."""
    groups = {}
    for p in posts:
        groups.setdefault(key(p), []).append(p["_eng"])
    ranked = sorted(((mean(v), k, len(v)) for k, v in groups.items() if len(v) >= min_posts), reverse=True)
    return [{"label": labels[k] if labels else f"{k}h", "avg": round(a, 1), "posts": n} for a, k, n in ranked[:3]]


def compute(bd):
    """Métricas objetivas a partir dos dados públicos."""
    followers = bd.get("followers_count") or 0
    media = (bd.get("media") or {}).get("data", [])
    now = timezone.now()
    tz = timezone.get_current_timezone()
    for m in media:
        m["_dt"] = _dt(m.get("timestamp"))
        m["_hidden"] = m.get("like_count") is None  # curtidas ocultas pelo dono do perfil
        m["_eng"] = (m.get("like_count") or 0) + (m.get("comments_count") or 0)
        m["_fmt"] = _fmt(m)
    dated = [m for m in media if m["_dt"]]
    last30 = [m for m in dated if m["_dt"] >= now - timedelta(days=30)]
    last90 = [m for m in dated if m["_dt"] >= now - timedelta(days=90)]
    gaps = [(a["_dt"] - b["_dt"]).days for a, b in zip(dated, dated[1:], strict=False)]
    pool = last90 or media
    # base de engajamento: posts com mais de 48 h e com curtidas visíveis
    base = [m for m in pool if not m["_hidden"] and (not m["_dt"] or m["_dt"] <= now - timedelta(hours=MATURE_HOURS))]
    base = base or [m for m in pool if not m["_hidden"]] or pool
    engs = [m["_eng"] for m in base]
    likes = [m.get("like_count") for m in base if m.get("like_count") is not None]
    comments = [m.get("comments_count") or 0 for m in base]
    fmt = Counter(m["_fmt"] for m in pool)
    fmt_eng = {k: _avg([m["_eng"] for m in base if m["_fmt"] == k]) for k in fmt}
    caps = [m.get("caption") or "" for m in pool]
    hashtags = [len(re.findall(r"#\w+", c)) for c in caps]
    with_cta = sum(1 for c in caps if CTA_RE.search(c))
    with_q = sum(1 for c in caps if "?" in c)
    with_emoji = sum(1 for c in caps if EMOJI_RE.search(c))
    first_lines = [len(c.strip().split("\n")[0]) for c in caps if c.strip()]
    weekdays = Counter(m["_dt"].astimezone(tz).weekday() for m in pool if m["_dt"])
    hours = Counter(m["_dt"].astimezone(tz).hour for m in pool if m["_dt"])
    dated_base = [m for m in base if m["_dt"]]
    top = sorted(media, key=lambda m: m["_eng"], reverse=True)[:6]
    worst = sorted(base, key=lambda m: m["_eng"])[:3]
    bio = bd.get("biography") or ""
    all_tags = Counter(t.lower() for c in caps for t in re.findall(r"#\w+", c))
    avg_eng = mean(engs) if engs else 0
    med_eng = median(engs) if engs else 0
    # tendência: últimos 30 dias x 31–90 dias
    recent = [m["_eng"] for m in base if m["_dt"] and m["_dt"] >= now - timedelta(days=30)]
    older = [m["_eng"] for m in base if m["_dt"] and m["_dt"] < now - timedelta(days=30)]
    trend = round((mean(recent) - mean(older)) * 100 / mean(older)) if recent and older and mean(older) else None
    # dependência de poucos posts virais
    total_eng = sum(engs)
    top3_share = round(sum(sorted(engs, reverse=True)[:3]) * 100 / total_eng) if total_eng and len(engs) >= 6 else None
    with_tags = [m["_eng"] for m in base if re.search(r"#\w+", m.get("caption") or "")]
    no_tags = [m["_eng"] for m in base if not re.search(r"#\w+", m.get("caption") or "")]
    best_fmt = max(((v, k) for k, v in fmt_eng.items() if v is not None
                    and sum(1 for m in base if m["_fmt"] == k) >= 2), default=(None, None))
    follows = bd.get("follows_count")

    def lift(pred):
        yes = [m["_eng"] for m in base if pred(m.get("caption") or "")]
        no = [m["_eng"] for m in base if not pred(m.get("caption") or "")]
        if len(yes) >= 3 and len(no) >= 3 and mean(no):
            return round((mean(yes) - mean(no)) * 100 / mean(no))
        return None

    bands = {}
    for label, lo, hi in CAPTION_BANDS:
        vals = [m["_eng"] for m in base if lo <= len(m.get("caption") or "") < hi]
        if vals:
            bands[label] = {"avg": round(mean(vals), 1), "posts": len(vals)}
    best_band = max(((v["avg"], k) for k, v in bands.items() if v["posts"] >= 3), default=(None, None))[1]
    timeline = [{"d": m["_dt"].astimezone(tz).strftime("%d/%m"), "e": m["_eng"], "f": m["_fmt"]}
                for m in sorted(dated_base, key=lambda m: m["_dt"])][-30:]
    ref = _engagement_reference(followers)
    potential = round(ref * followers / 100) if followers else None
    return {
        "followers": followers, "follows": follows, "media_count": bd.get("media_count"),
        "analyzed": len(media), "engagement_sample": len(base), "hidden_likes": sum(1 for m in pool if m["_hidden"]),
        "posts_30d": len(last30), "posts_90d": len(last90),
        "per_week": round(len(last90) / 13, 1) if last90 else 0,
        "days_since_last": (now - dated[0]["_dt"]).days if dated else None,
        "max_gap": max(gaps) if gaps else None, "median_gap": median(gaps) if gaps else None,
        "avg_likes": round(mean(likes), 1) if likes else None,
        "avg_comments": round(mean(comments), 1) if comments else None,
        "avg_engagement": round(avg_eng, 1), "median_engagement": round(med_eng, 1),
        "engagement_rate": round(avg_eng * 100 / followers, 2) if followers else None,
        "engagement_rate_median": round(med_eng * 100 / followers, 2) if followers else None,
        "engagement_trend_pct": trend, "top3_share_pct": top3_share,
        "comments_per_100_likes": round(sum(comments) * 100 / sum(likes), 1) if likes and sum(likes) else None,
        "formats": dict(fmt.most_common()), "format_engagement": fmt_eng,
        "best_format": best_fmt[1], "best_format_lift_pct": (round((best_fmt[0] - avg_eng) * 100 / avg_eng)
                                                             if best_fmt[0] and avg_eng else None),
        "caption_avg_chars": round(mean(len(c) for c in caps)) if caps else 0,
        "captions_with_cta_pct": round(with_cta * 100 / len(caps)) if caps else 0,
        "captions_with_question_pct": round(with_q * 100 / len(caps)) if caps else 0,
        "captions_with_emoji_pct": round(with_emoji * 100 / len(caps)) if caps else 0,
        "first_line_avg_chars": round(mean(first_lines)) if first_lines else 0,
        "avg_hashtags": round(mean(hashtags), 1) if hashtags else 0,
        "hashtag_effect_pct": (round((mean(with_tags) - mean(no_tags)) * 100 / mean(no_tags))
                               if len(with_tags) >= 3 and len(no_tags) >= 3 and mean(no_tags) else None),
        "top_hashtags": [t for t, _ in all_tags.most_common(8)],
        "weekdays": {WEEKDAYS[d]: n for d, n in sorted(weekdays.items())},
        "top_hours": [h for h, _ in hours.most_common(3)],
        "best_weekdays": _best_slot(dated_base, lambda m: m["_dt"].astimezone(tz).weekday(), WEEKDAYS),
        "best_hours": _best_slot(dated_base, lambda m: m["_dt"].astimezone(tz).hour),
        "follow_ratio": round(follows / followers, 2) if follows is not None and followers else None,
        "bio_chars": len(bio), "has_website": bool(bd.get("website")),
        "bio_has_cta": bool(CTA_RE.search(bio)) or "👇" in bio,
        "bio_has_contact": bool(re.search(r"\(?\d{2}\)?\s?9?\d{4}-?\d{4}|whats|📞|📲|@\w+\.\w+", bio.lower())),
        "bio_has_location": bool(re.search(r"📍|rua |av\.|avenida|centro|\b[A-ZÀ-Ú][a-zà-ú]+\s?[-/]\s?[A-Z]{2}\b", bio)),
        "top_posts": [_post(m) for m in top], "worst_posts": [_post(m) for m in worst],
        "cta_effect_pct": lift(lambda c: bool(CTA_RE.search(c))), "question_effect_pct": lift(lambda c: "?" in c),
        "caption_bands": bands, "best_caption_band": best_band, "timeline": timeline,
        "reference_rate": ref, "potential_interactions": potential,
        "potential_gap_pct": (round((potential - med_eng) * 100 / med_eng)
                              if potential and med_eng and potential > med_eng else None),
    }


def _post(m):
    return {"permalink": m.get("permalink"), "type": _fmt(m),
            "likes": m.get("like_count"), "comments": m.get("comments_count"), "date": m.get("timestamp", "")[:10],
            "image": m.get("thumbnail_url") or m.get("media_url") or "", "caption": (m.get("caption") or "")[:220]}


def _engagement_reference(followers):
    """Faixas de referência de mercado (aproximadas) para taxa de engajamento por post."""
    if followers < 1000:
        return 4.0
    if followers < 5000:
        return 3.0
    if followers < 20000:
        return 2.0
    if followers < 100000:
        return 1.5
    return 1.0


def diagnose(m):
    """Achados objetivos (severidade: alta, media, ok) e nota de 0 a 100, ponderada por área.

    As notas por área ficam em m["score_areas"] (Constância 25, Engajamento 25, Conteúdo 20, Conversão 15, Perfil 15).
    """
    f = []
    lost = {a: 0.0 for a, _ in AREAS}  # fração perdida em cada área (0 a 1)
    weight = dict(AREAS)

    def add(sev, area, title, detail, action, penalty=0.0):
        key = area if area in lost else {"Formatos": "Conteúdo", "Alcance": "Conteúdo"}.get(area, "Perfil")
        before = round(weight[key] * (1 - lost[key]))
        lost[key] = min(1.0, lost[key] + penalty)
        f.append({"severity": sev, "area": area, "title": title, "detail": detail, "action": action,
                  "points": before - round(weight[key] * (1 - lost[key]))})

    # Constância
    if m["days_since_last"] is None or m["days_since_last"] > 21:
        add("alta", "Constância", "Perfil parado", f"Última publicação há {m['days_since_last'] or '?'} dias.",
            "Retomar com calendário fixo de 3 a 4 posts por semana.", 0.9)
    elif m["per_week"] < 2:
        add("alta", "Constância", "Frequência baixa", f"Média de {m['per_week']} posts por semana nos últimos 90 dias.",
            "Subir para pelo menos 3 publicações semanais + stories diários.", 0.55)
    elif m["per_week"] < 3:
        add("media", "Constância", "Frequência pode subir", f"{m['per_week']} posts por semana.",
            "Chegar a 3 ou 4 posts por semana mantendo a qualidade.", 0.2)
    else:
        add("ok", "Constância", "Frequência adequada", f"{m['per_week']} posts por semana.", "Manter o ritmo.")
    if m["max_gap"] and m["max_gap"] > 14:
        add("media", "Constância", "Longos períodos sem postar", f"Maior intervalo: {m['max_gap']} dias.",
            "Agendar conteúdo com antecedência para não sumir do feed.", 0.25)

    # Engajamento
    ref = _engagement_reference(m["followers"])
    er = m.get("engagement_rate_median") or m["engagement_rate"]
    if er is not None:
        detail = (f"{er}% por post (mediana; referência de mercado para o porte: ~{ref}%)."
                  if m.get("engagement_rate_median") is not None else f"{er}% por post (referência ~{ref}%).")
        if er < ref / 2:
            add("alta", "Engajamento", "Engajamento muito baixo", detail,
                "Conteúdo mais útil e conversacional, carrosséis educativos e chamadas para comentar.", 0.7)
        elif er < ref:
            add("media", "Engajamento", "Engajamento abaixo da referência", detail,
                "Testar formatos e ganchos nos primeiros segundos/slide.", 0.35)
        else:
            add("ok", "Engajamento", "Bom engajamento", detail,
                "Aproveitar a audiência ativa com ofertas e chamadas de agendamento.")
    trend = m.get("engagement_trend_pct")
    if trend is not None:
        if trend <= -30:
            add("alta", "Engajamento", "Engajamento em queda",
                f"Os posts dos últimos 30 dias têm {abs(trend)}% menos interações que os dos 2 meses anteriores.",
                "Rever o que mudou (formato, tema, horário) e voltar ao que funcionava nos melhores posts.", 0.3)
        elif trend >= 20:
            add("ok", "Engajamento", "Engajamento crescendo",
                f"+{trend}% de interações por post nos últimos 30 dias.", "Dobrar a aposta no que está funcionando.")
    share = m.get("top3_share_pct")
    if share is not None and share >= 60:
        add("media", "Engajamento", "Resultado concentrado em poucos posts",
            f"Os 3 melhores posts somam {share}% de todas as interações.",
            "Transformar o tema dos posts campeões em série e repetir o formato.", 0.15)
    cpl = m.get("comments_per_100_likes")
    if cpl is not None and cpl < 1.5 and m["followers"] >= 300:
        add("media", "Engajamento", "Pouca conversa nos comentários",
            f"{cpl} comentários a cada 100 curtidas.",
            "Fazer perguntas na legenda e responder todos os comentários na primeira hora.", 0.15)

    # Conteúdo e formatos
    fmts = m["formats"]
    total = sum(fmts.values()) or 1
    if fmts.get("Vídeo/Reels", 0) / total < 0.25:
        add("alta", "Formatos", "Pouco uso de Reels", f"{fmts.get('Vídeo/Reels', 0)} de {total} posts são vídeos.",
            "Incluir 2 Reels por semana: bastidores, antes e depois, dicas rápidas.", 0.4)
    if fmts.get("Carrossel", 0) / total < 0.2:
        add("media", "Formatos", "Poucos carrosséis", f"{fmts.get('Carrossel', 0)} de {total} posts são carrosséis.",
            "Carrosséis educativos geram salvamentos e compartilhamentos.", 0.2)
    if m.get("best_format") and (m.get("best_format_lift_pct") or 0) >= 25:
        add("ok", "Formatos", f"{m['best_format']} é o formato campeão",
            f"Rende {m['best_format_lift_pct']}% mais interações que a média do perfil.",
            f"Aumentar a proporção de {m['best_format'].lower()} no calendário.")
    if m["caption_avg_chars"] < 80:
        add("media", "Conteúdo", "Legendas muito curtas", f"Média de {m['caption_avg_chars']} caracteres.",
            "Legendas com gancho, valor e chamada para ação.", 0.2)
    if m.get("first_line_avg_chars", 0) > 125:
        add("media", "Conteúdo", "Gancho da legenda longo demais",
            f"A primeira linha tem em média {m['first_line_avg_chars']} caracteres e é cortada no feed.",
            "Abrir a legenda com uma frase curta e curiosa (até ~90 caracteres).", 0.1)
    if m["avg_hashtags"] == 0:
        add("media", "Alcance", "Sem hashtags", "Nenhuma hashtag nas publicações analisadas.",
            "Usar de 3 a 8 hashtags de nicho e de localização.", 0.15)
    elif m["avg_hashtags"] > 15:
        add("media", "Alcance", "Excesso de hashtags", f"Média de {m['avg_hashtags']} por post.",
            "Reduzir para hashtags relevantes de nicho e cidade.", 0.1)

    # Conversão
    if m["captions_with_cta_pct"] < 40:
        add("alta", "Conversão", "Legendas sem chamada para ação",
            f"Só {m['captions_with_cta_pct']}% das legendas pedem uma ação.",
            "Terminar cada post com uma chamada clara: agendar, chamar no direct, comentar.", 0.6)
    elif m["captions_with_cta_pct"] < 70:
        add("media", "Conversão", "Chamada para ação em parte dos posts",
            f"{m['captions_with_cta_pct']}% das legendas pedem uma ação.",
            "Padronizar uma chamada no final de toda legenda.", 0.25)
    if m.get("captions_with_question_pct", 100) < 15:
        add("media", "Conversão", "Poucas perguntas ao público",
            f"Só {m.get('captions_with_question_pct', 0)}% das legendas fazem uma pergunta.",
            "Perguntas simples (\"qual você escolheria?\") aumentam comentários e alcance.", 0.2)

    # Perfil
    if not m["has_website"]:
        add("alta", "Perfil", "Sem link na bio", "O perfil não tem site/link cadastrado.",
            "Colocar link de agendamento ou WhatsApp na bio (página de links).", 0.45)
    if not m["bio_has_cta"]:
        add("media", "Perfil", "Bio sem chamada para ação", "A bio não diz o que o visitante deve fazer.",
            "Bio com proposta de valor, cidade e chamada: “Agende pelo link 👇”.", 0.25)
    if m["bio_chars"] < 40:
        add("media", "Perfil", "Bio pouco informativa", f"Bio com {m['bio_chars']} caracteres.",
            "Explicar o que faz, para quem, onde e como contratar.", 0.2)
    if not m.get("bio_has_contact") and not m["has_website"]:
        add("media", "Perfil", "Sem contato visível", "Nem link nem telefone/WhatsApp na bio.",
            "Deixar um caminho direto para falar com a empresa.", 0.15)
    ratio = m.get("follow_ratio")
    if ratio is not None and ratio > 1.5 and m["followers"] < 5000:
        add("media", "Perfil", "Segue muito mais do que é seguido",
            f"Segue {m['follows']} perfis para {m['followers']} seguidores.",
            "Parar com o seguir-para-ser-seguido; isso passa pouca autoridade.", 0.1)

    # Efeitos medidos no próprio perfil (comparação entre posts)
    cta = m.get("cta_effect_pct")
    if cta is not None and cta >= 20:
        add("ok", "Conversão", "Chamada para ação funciona neste perfil",
            f"Posts com chamada para ação têm {cta}% mais interações que os sem chamada.",
            "Colocar chamada no fim de todas as legendas.")
    q = m.get("question_effect_pct")
    if q is not None and q >= 20:
        add("ok", "Conversão", "Perguntas puxam engajamento",
            f"Posts com pergunta na legenda têm {q}% mais interações.", "Fechar mais legendas com uma pergunta simples.")
    band = m.get("best_caption_band")
    if band:
        add("ok", "Conteúdo", f"Legenda que mais rende: {band.split(' (')[0].lower()}",
            f"Legendas no tamanho \"{band}\" têm a melhor média de interações do perfil.",
            "Usar esse tamanho de legenda como padrão nos próximos posts.")
    gap = m.get("potential_gap_pct")
    if gap and gap >= 50:
        add("media", "Engajamento", "Espaço para crescer em interações",
            f"Na referência de mercado, o perfil teria cerca de {m['potential_interactions']} interações por post "
            f"({gap}% acima da mediana atual).",
            "Aplicar o plano de ação e medir de novo em 30 dias.")

    # Avisos de qualidade dos dados (não mexem na nota)
    if m.get("hidden_likes"):
        add("ok", "Dados", "Curtidas ocultas em alguns posts",
            f"{m['hidden_likes']} post(s) escondem as curtidas e ficaram fora da média de engajamento.",
            "Para avaliar melhor, compare também os comentários.")
    if m["analyzed"] < 6:
        add("media", "Dados", "Poucas publicações para analisar", f"Só {m['analyzed']} publicações disponíveis.",
            "A nota fica mais confiável com pelo menos 9 posts publicados.")

    areas = {a: round(w * (1 - lost[a])) for a, w in AREAS}
    m["score_areas"] = [{"area": a, "score": areas[a], "max": w, "pct": round(areas[a] * 100 / w)} for a, w in AREAS]
    order = {"alta": 0, "media": 1, "ok": 2}
    f.sort(key=lambda x: (order.get(x["severity"], 3), -x.get("points", 0)))
    score = max(0, min(100, sum(areas.values())))
    m["score_label"] = score_label(score)
    m["action_plan"] = [{"title": x["title"], "action": x["action"], "area": x["area"], "points": x["points"]}
                        for x in sorted((x for x in f if x.get("points", 0) > 0), key=lambda x: -x["points"])[:5]]
    m["recoverable_points"] = sum(x["points"] for x in m["action_plan"])
    return f, score


def score_label(score):
    if score >= 80:
        return "Excelente"
    if score >= 65:
        return "Bom"
    if score >= 45:
        return "Regular"
    return "Crítico"


PROMPT = """Você é um consultor sênior de marketing no Instagram. Analise o perfil @{username} para eu (agência)
abordar este cliente e vender meus serviços.
Segmento informado: {niche}
O que eu quero vender: {goal}

DADOS REAIS DO PERFIL (API oficial):
{data}

ACHADOS AUTOMÁTICOS:
{findings}

LEGENDAS RECENTES (amostra):
{captions}

Escreva em português do Brasil, em Markdown, com exatamente estas seções (use ## para títulos e - para listas):
## Resumo executivo
(3 a 4 frases diretas sobre a situação do perfil e a oportunidade)
## Pontos fortes
## O que está travando o crescimento
## O que o perfil precisa publicar
(tipos de publicação com frequência semanal sugerida e o objetivo de cada um)
## 10 ideias de conteúdo prontas
(título + formato)
## Ajustes no perfil
(bio, destaques, link, foto)
## Plano de 90 dias
## Como abordar o cliente
(mensagem curta de WhatsApp/direct pronta para enviar + 3 argumentos de venda + resposta para a objeção “está caro”)
Use os indicadores best_format, best_weekdays, best_hours, engagement_trend_pct, top3_share_pct, hashtag_effect_pct,
cta_effect_pct, question_effect_pct, best_caption_band, potential_interactions, score_areas e action_plan quando
existirem, citando o número. O plano de 90 dias deve começar pelos itens de action_plan (maior pontuação primeiro). Seja conciso, use até 550 palavras e complete todas as seções. Use somente os números fornecidos; não invente métricas, preços ou resultados garantidos."""


class AuditStopped(Exception):
    pass


def run_audit(audit: ProfileAudit):
    active = ProfileAudit.objects.filter(pk=audit.pk, status=ProfileAudit.STATUS_PENDING,
                                         audit_started=audit.audit_started)

    def check():
        if not active.exists():
            raise AuditStopped()

    def persist():
        if not active.update(**{k: getattr(audit, k) for k in (
                "status", "error", "finished_at", "profile", "metrics", "findings", "score", "ai_text", "ai_error")}):
            raise AuditStopped()

    check()
    if audit.profile and audit.metrics and audit.score is not None:
        bd, metrics, findings = audit.profile, audit.metrics, audit.findings
    else:
        try:
            bd = fetch_profile(audit.company, audit.username)
        except AuditError as exc:
            audit.status, audit.error = ProfileAudit.STATUS_ERROR, str(exc)[:500]
            audit.finished_at = timezone.now()
            persist()
            return audit
        metrics = compute(bd)
        findings, score = diagnose(metrics)
        audit.profile = {k: bd.get(k) for k in ("username", "name", "biography", "website", "profile_picture_url",
                                                "followers_count", "follows_count", "media_count")}
        audit.metrics, audit.findings, audit.score = metrics, findings, score
        persist()
    compact = {k: v for k, v in metrics.items()
               if k not in ("top_posts", "worst_posts", "weekdays", "top_hours", "timeline")}
    compact["melhores_posts"] = [{k: p[k] for k in ("type", "likes", "comments", "caption")}
                                 for p in metrics["top_posts"][:3]]
    caps = [p["caption"] for p in metrics["top_posts"]][:6]
    prompt = PROMPT.format(
        username=audit.username, niche=audit.niche or "não informado (deduza pela bio e legendas)",
        goal=audit.goal or "gestão de Instagram (social media), criação de conteúdo e anúncios",
        data=json.dumps({"bio": bd.get("biography"), "site": bd.get("website"), **compact}, ensure_ascii=False),
        findings="\n".join(f"- [{x['severity']}] {x['title']}: {x['detail']}" for x in findings),
        captions="\n".join(f"- {c}" for c in caps if c) or "(sem legendas)")
    try:
        audit.ai_text = ai.run(audit.company, audit.created_by, "analise_perfil", prompt, max_tokens=2100, checkpoint=check).strip()
        audit.ai_error = ""
    except ai.AIUnavailable as exc:
        audit.ai_error = str(exc)[:500]
        if audit.audit_attempts < 2 and not any(x in str(exc) for x in ("Créditos de IA", "Nenhum provedor")):
            raise
        audit.ai_text = ""
    audit.status = ProfileAudit.STATUS_DONE
    audit.finished_at = timezone.now()
    persist()
    return audit
