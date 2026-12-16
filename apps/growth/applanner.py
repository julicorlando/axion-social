"""Integração de entrada com o ApPlanner (ou qualquer sistema de agenda).

O ApPlanner (ou um script/automação externa) envia eventos para a API do Axion; o Axion cria a arte e a
publicação para aprovação. Nada é alterado no ApPlanner: a integração é só de entrada, autenticada pela
chave de API da empresa.

Eventos aceitos (campo ``tipo``):
- ``horarios_livres``: {"data": "2026-12-16", "horarios": ["14:00", "15:30"], "profissional": "", "servico": ""}
- ``servico_novo``: {"nome": "Corte + barba", "descricao": "...", "preco": "R$ 60", "duracao": "45 min"}
- ``promocao``: {"titulo": "...", "descricao": "...", "validade": "até sexta"}
"""
from datetime import date

from apps.publications.models import PostType

from .content import create_post
from .models import IntegrationEvent, IntegrationSettings

KINDS = ("horarios_livres", "servico_novo", "promocao")


class IntegrationError(ValueError):
    pass


def _fmt_day(value):
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        return "hoje"
    today = date.today()
    if d == today:
        return "hoje"
    if (d - today).days == 1:
        return "amanhã"
    return d.strftime("%d/%m")


def handle_event(company, user, kind, payload):
    if kind not in KINDS:
        raise IntegrationError(f"Tipo de evento desconhecido. Use: {', '.join(KINDS)}.")
    cfg, _ = IntegrationSettings.objects.get_or_create(company=company)
    ev = IntegrationEvent.objects.create(company=company, kind=kind, payload=payload)
    try:
        pub = _build(company, user, kind, payload, cfg)
    except IntegrationError as exc:
        ev.error = str(exc)[:300]
        ev.save(update_fields=["error"])
        raise
    ev.publication = pub
    ev.save(update_fields=["publication"])
    return ev


def _build(company, user, kind, p, cfg):
    name = company.trade_name
    if kind == "horarios_livres":
        horarios = [str(h).strip()[:5] for h in (p.get("horarios") or []) if str(h).strip()]
        if not horarios:
            raise IntegrationError("Informe ao menos um horário em 'horarios'.")
        quando = _fmt_day(p.get("data", ""))
        extra = " · ".join(x for x in [p.get("servico", ""), p.get("profissional", "")] if x)
        spec = {"titulo": f"Horários livres {quando}", "destaque": "livres",
                "texto": " · ".join(h.replace(":00", "h").replace(":", "h") for h in horarios[:8])
                + (f"\n{extra}" if extra else ""),
                "cta": "Garanta o seu horário", "cta_detalhe": cfg.cta_detail, "visual": quando.upper()}
        return create_post(company, user, title=f"Horários livres {quando}", post_type=PostType.STORY,
                           slides=[spec], niche=cfg.niche, submit=cfg.auto_submit, source="applanner")
    if kind == "servico_novo":
        nome = (p.get("nome") or "").strip()
        if not nome:
            raise IntegrationError("Informe o 'nome' do serviço.")
        detalhes = " · ".join(x for x in [p.get("duracao", ""), p.get("preco", "")] if x)
        desc = (p.get("descricao") or "").strip()
        spec = {"titulo": f"Novo: {nome}", "destaque": "Novo:", "texto": desc[:160] or detalhes,
                "tag": "NOVIDADE", "visual": "NOVO"}
        caption = (f"✨ Novidade na {name}: {nome}!\n\n{desc}\n\n{detalhes}\n\n"
                   "📅 Agende pelo link na bio.").replace("\n\n\n\n", "\n\n").strip()
        return create_post(company, user, title=f"Serviço novo: {nome}", post_type=PostType.IMAGE, slides=[spec],
                           caption=caption, niche=cfg.niche, submit=cfg.auto_submit, source="applanner")
    titulo = (p.get("titulo") or "").strip()
    if not titulo:
        raise IntegrationError("Informe o 'titulo' da promoção.")
    spec = {"titulo": titulo, "texto": (p.get("descricao") or "")[:160],
            "cta": p.get("validade") or "Aproveite", "cta_detalhe": cfg.cta_detail, "visual": "%"}
    return create_post(company, user, title=f"Promoção: {titulo}", post_type=PostType.STORY, slides=[spec],
                       niche=cfg.niche, submit=cfg.auto_submit, source="applanner")
