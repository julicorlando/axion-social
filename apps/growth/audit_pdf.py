"""PDF da análise de perfil para enviar ao cliente."""
import io
import re

from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

SEV = {"alta": ("#DC2626", "Prioridade alta"), "media": ("#D97706", "Atenção"), "ok": ("#059669", "Ok")}


def _clean(t):
    """Helvetica só tem Latin-1: troca aspas tipográficas e remove emojis."""
    t = str(t or "").translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "…": "..."}))
    return "".join(ch for ch in t if ord(ch) < 256).strip()


def _inline(t):
    t = escape(_clean(t))
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)


def build(audit, include_pitch=False):
    company = audit.company
    m = audit.metrics
    brand = colors.HexColor(company.primary_color or "#7C3AED")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"Diagnóstico @{audit.username}")
    st = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=st["Title"], textColor=brand, alignment=0, fontSize=22)
    h2 = ParagraphStyle("h2", parent=st["Heading2"], textColor=colors.HexColor("#0F172A"), spaceBefore=12)
    body = ParagraphStyle("b", parent=st["Normal"], fontSize=10, leading=14)
    small = ParagraphStyle("s", parent=body, fontSize=8.5, textColor=colors.HexColor("#64748B"))
    story = [Paragraph(f"Diagnóstico do Instagram - @{escape(audit.username)}", h1),
             Paragraph(f"Preparado por {escape(company.trade_name)} em {timezone.localtime(audit.created_at):%d/%m/%Y}",
                       small), Spacer(1, 8)]
    kpis = [("Nota do perfil", f"{audit.score}/100"), ("Seguidores", f"{m.get('followers', 0):,}".replace(",", ".")),
            ("Posts por semana", str(m.get("per_week", "—"))), ("Engajamento/post",
                                                                  f"{m['engagement_rate']}%" if m.get(
                                                                      "engagement_rate") is not None else "—"),
            ("Última publicação", f"há {m['days_since_last']} dias" if m.get("days_since_last") is not None else "—"),
            ("Legendas com chamada", f"{m.get('captions_with_cta_pct', 0)}%")]
    cells = [Paragraph(f"<font size=8 color='#64748B'>{a}</font><br/><b><font size=14>{b}</font></b>", body)
             for a, b in kpis]
    t = Table([cells[0:3], cells[3:6]], colWidths=[58 * mm] * 3)
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), .5, colors.HexColor("#E2E8F0")),
                           ("INNERGRID", (0, 0), (-1, -1), .5, colors.HexColor("#E2E8F0")),
                           ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story += [t, Paragraph("Dados públicos obtidos pela API oficial do Instagram (últimas publicações).", small)]
    if m.get("score_areas"):
        story.append(Paragraph("Nota por área", h2))
        at = Table([[Paragraph(f"<font size=8 color='#64748B'>{escape(x['area'])}</font><br/>"
                               f"<b><font size=12>{x['score']}/{x['max']}</font></b>", body) for x in m["score_areas"]]],
                   colWidths=[34.8 * mm] * len(m["score_areas"]))
        at.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), .5, colors.HexColor("#E2E8F0")),
                                ("INNERGRID", (0, 0), (-1, -1), .5, colors.HexColor("#E2E8F0")),
                                ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story.append(at)
    if m.get("action_plan"):
        story.append(Paragraph(f"Plano de ação priorizado (até +{m.get('recoverable_points', 0)} pontos)", h2))
        story.append(ListFlowable([ListItem(Paragraph(
            f"<b>{escape(_clean(i['action']))}</b> <font color='#64748B'>({escape(_clean(i['title']))} · "
            f"+{i['points']} pts)</font>", body), leftIndent=10) for i in m["action_plan"]],
            bulletType="1", leftIndent=14))
    works = []
    if m.get("best_format"):
        works.append(f"Formato campeão: {m['best_format']}")
    if m.get("best_weekdays"):
        works.append("Melhores dias: " + ", ".join(d["label"] for d in m["best_weekdays"]))
    if m.get("best_hours"):
        works.append("Melhores horários: " + ", ".join(d["label"] for d in m["best_hours"]))
    if m.get("best_caption_band"):
        works.append(f"Legenda que mais rende: {m['best_caption_band']}")
    for key, label in (("cta_effect_pct", "Posts com chamada para ação x sem"), ("question_effect_pct",
                       "Posts com pergunta x sem"), ("hashtag_effect_pct", "Posts com hashtag x sem"),
                       ("engagement_trend_pct", "Tendência de interações (30 dias)")):
        if m.get(key) is not None:
            works.append(f"{label}: {'+' if m[key] > 0 else ''}{m[key]}%")
    if works:
        story.append(Paragraph("O que funciona neste perfil", h2))
        story.append(ListFlowable([ListItem(Paragraph(escape(w), body), leftIndent=10) for w in works],
                                  bulletType="bullet", leftIndent=12))
    story.append(Paragraph("Pontos analisados", h2))
    rows = []
    for f in audit.findings:
        color, label = SEV.get(f["severity"], SEV["media"])
        rows.append([Paragraph(f"<font color='{color}'><b>{label}</b></font><br/><font size=8>{escape(f['area'])}</font>",
                               body),
                     Paragraph(f"<b>{escape(_clean(f['title']))}</b> - {escape(_clean(f['detail']))}<br/>"
                               f"<font color='#475569'><b>Ação:</b> {escape(_clean(f['action']))}</font>", body)])
    if rows:
        ft = Table(rows, colWidths=[32 * mm, 142 * mm])
        ft.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LINEBELOW", (0, 0), (-1, -1), .3, colors.HexColor("#E2E8F0")),
                                ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story.append(ft)
    text = audit.ai_text or ""
    if not include_pitch:  # a abordagem comercial é só para você
        text = re.split(r"(?im)^#+\s*como abordar", text)[0]
    items = []

    def flush():
        if items:
            story.append(ListFlowable([ListItem(Paragraph(i, body), leftIndent=10) for i in items],
                                      bulletType="bullet", leftIndent=12))
            items.clear()

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if mt := re.match(r"^#+\s*(.*)", s):
            flush()
            story.append(Paragraph(_inline(mt.group(1)), h2))
        elif mt := re.match(r"^(?:[-*•]|\d+[.)])\s+(.*)", s):
            items.append(_inline(mt.group(1)))
        else:
            flush()
            story.append(Paragraph(_inline(s), body))
    flush()
    doc.build(story)
    return buf.getvalue()
