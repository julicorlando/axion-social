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
          "media_url,thumbnail_url,permalink}}}}")
CTA_WORDS = ("agende", "agendar", "chame", "clique", "link", "whatsapp", "comente", "reserve", "peça", "compre",
             "garanta", "marque", "fale", "ligue", "orçamento", "direct", "dm", "saiba mais", "acesse")
FORMAT_LABELS = {"IMAGE": "Imagem", "CAROUSEL_ALBUM": "Carrossel", "VIDEO": "Vídeo/Reels"}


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


def compute(bd):
    """Métricas objetivas a partir dos dados públicos."""
    followers = bd.get("followers_count") or 0
    media = (bd.get("media") or {}).get("data", [])
    now = timezone.now()
    for m in media:
        m["_dt"] = _dt(m.get("timestamp"))
        m["_eng"] = (m.get("like_count") or 0) + (m.get("comments_count") or 0)
    dated = [m for m in media if m["_dt"]]
    last30 = [m for m in dated if m["_dt"] >= now - timedelta(days=30)]
    last90 = [m for m in dated if m["_dt"] >= now - timedelta(days=90)]
    gaps = [(a["_dt"] - b["_dt"]).days for a, b in zip(dated, dated[1:], strict=False)]
    base = last90 or media
    engs = [m["_eng"] for m in base]
    likes = [m.get("like_count") for m in base if m.get("like_count") is not None]
    comments = [m.get("comments_count") or 0 for m in base]
    fmt = Counter(m.get("media_type", "IMAGE") for m in base)
    fmt_eng = {}
    for k in fmt:
        vals = [m["_eng"] for m in base if m.get("media_type") == k]
        fmt_eng[FORMAT_LABELS.get(k, k)] = round(mean(vals), 1) if vals else None
    caps = [m.get("caption") or "" for m in base]
    hashtags = [len(re.findall(r"#\w+", c)) for c in caps]
    with_cta = sum(1 for c in caps if any(w in c.lower() for w in CTA_WORDS))
    weekdays = Counter(m["_dt"].astimezone(timezone.get_current_timezone()).weekday() for m in base if m["_dt"])
    hours = Counter(m["_dt"].astimezone(timezone.get_current_timezone()).hour for m in base if m["_dt"])
    top = sorted(media, key=lambda m: m["_eng"], reverse=True)[:6]
    worst = sorted(base, key=lambda m: m["_eng"])[:3]
    bio = bd.get("biography") or ""
    all_tags = Counter(t.lower() for c in caps for t in re.findall(r"#\w+", c))
    avg_eng = mean(engs) if engs else 0
    return {
        "followers": followers, "follows": bd.get("follows_count"), "media_count": bd.get("media_count"),
        "analyzed": len(media), "posts_30d": len(last30), "posts_90d": len(last90),
        "per_week": round(len(last90) / 13, 1) if last90 else 0,
        "days_since_last": (now - dated[0]["_dt"]).days if dated else None,
        "max_gap": max(gaps) if gaps else None, "median_gap": median(gaps) if gaps else None,
        "avg_likes": round(mean(likes), 1) if likes else None,
        "avg_comments": round(mean(comments), 1) if comments else None,
        "avg_engagement": round(avg_eng, 1),
        "engagement_rate": round(avg_eng * 100 / followers, 2) if followers else None,
        "formats": {FORMAT_LABELS.get(k, k): v for k, v in fmt.most_common()}, "format_engagement": fmt_eng,
        "caption_avg_chars": round(mean(len(c) for c in caps)) if caps else 0,
        "captions_with_cta_pct": round(with_cta * 100 / len(caps)) if caps else 0,
        "avg_hashtags": round(mean(hashtags), 1) if hashtags else 0,
        "top_hashtags": [t for t, _ in all_tags.most_common(8)],
        "weekdays": {["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"][d]: n for d, n in sorted(weekdays.items())},
        "top_hours": [h for h, _ in hours.most_common(3)],
        "bio_chars": len(bio), "has_website": bool(bd.get("website")),
        "bio_has_cta": any(w in bio.lower() for w in CTA_WORDS),
        "bio_has_contact": bool(re.search(r"\(?\d{2}\)?\s?9?\d{4}-?\d{4}|whats|📞|📲|@\w+\.\w+", bio.lower())),
        "top_posts": [_post(m) for m in top], "worst_posts": [_post(m) for m in worst],
    }


def _post(m):
    return {"permalink": m.get("permalink"), "type": FORMAT_LABELS.get(m.get("media_type"), m.get("media_type")),
            "likes": m.get("like_count"), "comments": m.get("comments_count"), "date": m.get("timestamp", "")[:10],
            "image": m.get("thumbnail_url") or m.get("media_url") or "", "caption": (m.get("caption") or "")[:220]}


def _engagement_reference(followers):
    """Faixas de referência de mercado (aproximadas) para taxa de engajamento por post."""
    if followers < 5000:
        return 3.0
    if followers < 20000:
        return 2.0
    if followers < 100000:
        return 1.5
    return 1.0


def diagnose(m):
    """Achados objetivos (severidade: alta, media, ok) e nota de 0 a 100."""
    f = []

    def add(sev, area, title, detail, action):
        f.append({"severity": sev, "area": area, "title": title, "detail": detail, "action": action})

    score = 100
    if m["days_since_last"] is None or m["days_since_last"] > 21:
        add("alta", "Constância", "Perfil parado",
            f"Última publicação há {m['days_since_last'] or '?'} dias.",
            "Retomar com calendário fixo de 3 a 4 posts por semana.")
        score -= 25
    elif m["per_week"] < 2:
        add("alta", "Constância", "Frequência baixa", f"Média de {m['per_week']} posts por semana nos últimos 90 dias.",
            "Subir para pelo menos 3 publicações semanais + stories diários.")
        score -= 15
    else:
        add("ok", "Constância", "Frequência adequada", f"{m['per_week']} posts por semana.", "Manter o ritmo.")
    if m["max_gap"] and m["max_gap"] > 14:
        add("media", "Constância", "Longos períodos sem postar", f"Maior intervalo: {m['max_gap']} dias.",
            "Agendar conteúdo com antecedência para não sumir do feed.")
        score -= 7
    ref = _engagement_reference(m["followers"])
    er = m["engagement_rate"]
    if er is not None:
        if er < ref / 2:
            add("alta", "Engajamento", "Engajamento muito baixo",
                f"{er}% por post (referência de mercado para o porte: ~{ref}%).",
                "Conteúdo mais útil e conversacional, carrosséis educativos e chamadas para comentar.")
            score -= 20
        elif er < ref:
            add("media", "Engajamento", "Engajamento abaixo da referência",
                f"{er}% por post (referência ~{ref}%).", "Testar formatos e ganchos nos primeiros segundos/slide.")
            score -= 10
        else:
            add("ok", "Engajamento", "Bom engajamento", f"{er}% por post (referência ~{ref}%).",
                "Aproveitar a audiência ativa com ofertas e chamadas de agendamento.")
    fmts = m["formats"]
    total = sum(fmts.values()) or 1
    if fmts.get("Vídeo/Reels", 0) / total < 0.25:
        add("alta", "Formatos", "Pouco uso de Reels", f"{fmts.get('Vídeo/Reels', 0)} de {total} posts são vídeos.",
            "Incluir 2 Reels por semana: bastidores, antes e depois, dicas rápidas.")
        score -= 12
    if fmts.get("Carrossel", 0) / total < 0.2:
        add("media", "Formatos", "Poucos carrosséis", f"{fmts.get('Carrossel', 0)} de {total} posts são carrosséis.",
            "Carrosséis educativos geram salvamentos e compartilhamentos.")
        score -= 6
    if m["captions_with_cta_pct"] < 40:
        add("alta", "Conversão", "Legendas sem chamada para ação",
            f"Só {m['captions_with_cta_pct']}% das legendas pedem uma ação.",
            "Terminar cada post com uma chamada clara: agendar, chamar no direct, comentar.")
        score -= 10
    if m["caption_avg_chars"] < 80:
        add("media", "Conteúdo", "Legendas muito curtas", f"Média de {m['caption_avg_chars']} caracteres.",
            "Legendas com gancho, valor e chamada para ação.")
        score -= 5
    if m["avg_hashtags"] == 0:
        add("media", "Alcance", "Sem hashtags", "Nenhuma hashtag nas publicações analisadas.",
            "Usar de 3 a 8 hashtags de nicho e de localização.")
        score -= 4
    elif m["avg_hashtags"] > 15:
        add("media", "Alcance", "Excesso de hashtags", f"Média de {m['avg_hashtags']} por post.",
            "Reduzir para hashtags relevantes de nicho e cidade.")
        score -= 3
    if not m["has_website"]:
        add("alta", "Perfil", "Sem link na bio", "O perfil não tem site/link cadastrado.",
            "Colocar link de agendamento ou WhatsApp na bio (página de links).")
        score -= 10
    if not m["bio_has_cta"]:
        add("media", "Perfil", "Bio sem chamada para ação", "A bio não diz o que o visitante deve fazer.",
            "Bio com proposta de valor, cidade e chamada: “Agende pelo link 👇”.")
        score -= 5
    if m["bio_chars"] < 40:
        add("media", "Perfil", "Bio pouco informativa", f"Bio com {m['bio_chars']} caracteres.",
            "Explicar o que faz, para quem, onde e como contratar.")
        score -= 4
    return f, max(0, min(100, score))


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
Seja conciso, use até 550 palavras e complete todas as seções. Use somente os números fornecidos; não invente métricas, preços ou resultados garantidos."""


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
    compact = {k: v for k, v in metrics.items() if k not in ("top_posts", "worst_posts")}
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
