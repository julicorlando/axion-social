"""Relatório mensal em PDF (dados reais da API; métricas indisponíveis aparecem como “—”)."""
import io
from calendar import monthrange
from datetime import date
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.analytics.models import MediaInsight
from apps.analytics.selectors import account_summary
from apps.publications.models import Publication, PublicationStatus

from .models import BioClick, ReportSettings

MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
          "novembro", "dezembro"]


def previous_month(today=None):
    today = today or timezone.localdate()
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return date(y, m, 1), date(y, m, monthrange(y, m)[1])


def _n(v, suffix=""):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.2f}".replace(".", ",") + suffix
    return f"{v:,}".replace(",", ".") + suffix


def collect(company, start, end):
    s = account_summary(company, start, end)
    tz = ZoneInfo(company.timezone or "America/Recife")
    media = list(MediaInsight.objects.filter(company=company, posted_at__date__gte=start, posted_at__date__lte=end))

    def score(m):
        return m.total_interactions if m.total_interactions is not None else (m.likes or 0) + (m.comments or 0)

    top = sorted(media, key=score, reverse=True)[:5]
    per_week = [0, 0, 0, 0, 0]
    for m in media:
        per_week[min((m.posted_at.astimezone(tz).day - 1) // 7, 4)] += score(m)
    return {
        "summary": s, "posts": len(media), "top": top, "score": score, "per_week": per_week,
        "published_axion": Publication.objects.filter(company=company, status=PublicationStatus.PUBLICADO,
                                                      published_at__date__gte=start,
                                                      published_at__date__lte=end).count(),
        "bio_clicks": BioClick.objects.filter(link__page__company=company, created_at__date__gte=start,
                                              created_at__date__lte=end).count(),
    }


def build_pdf(company, start, end):
    data = collect(company, start, end)
    s = data["summary"]
    brand = colors.HexColor(company.primary_color or "#7C3AED")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"Relatório {company.trade_name}")
    st = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=st["Title"], textColor=brand, alignment=0, fontSize=22, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=st["Heading2"], textColor=colors.HexColor("#0F172A"), spaceBefore=12)
    small = ParagraphStyle("s", parent=st["Normal"], fontSize=8.5, textColor=colors.HexColor("#64748B"))
    body = ParagraphStyle("b", parent=st["Normal"], fontSize=10, leading=14)
    period = f"{MONTHS[start.month - 1]} de {start.year}"
    story = [Paragraph(f"Relatório mensal · {company.trade_name}", h1),
             Paragraph(f"Período: {start:%d/%m/%Y} a {end:%d/%m/%Y} ({period})", small), Spacer(1, 10)]
    kpis = [
        ("Seguidores (fim do mês)", _n(s.get("last_followers"))),
        ("Crescimento de seguidores", _n(s.get("followers_growth"))),
        ("Alcance", _n(s.get("reach"))),
        ("Interações", _n(s.get("interactions"))),
        ("Curtidas", _n(s.get("likes"))),
        ("Comentários", _n(s.get("comments"))),
        ("Salvamentos", _n(s.get("saves"))),
        ("Taxa de engajamento", _n(s.get("engagement_rate"), "%")),
        ("Publicações no período", _n(data["posts"])),
        ("Publicadas pelo Axion", _n(data["published_axion"])),
        ("Cliques no link da bio", _n(data["bio_clicks"])),
    ]
    def cell(item):
        return Paragraph(f"<font size=8 color='#64748B'>{item[0]}</font><br/><b><font size=15>{item[1]}</font></b>",
                         body)

    table = [[cell(kpis[i]), cell(kpis[i + 1]) if i + 1 < len(kpis) else ""] for i in range(0, len(kpis), 2)]
    t = Table(table, colWidths=[87 * mm, 87 * mm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                           ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                           ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10)]))
    story += [t]
    if s.get("from_posts"):
        story.append(Paragraph("Curtidas e comentários somados das publicações do período (a conta ainda não "
                               "liberou os insights completos da Meta).", small))
    if any(data["per_week"]):
        story.append(Paragraph("Interações por semana", h2))
        d = Drawing(170 * mm, 55 * mm)
        ch = VerticalBarChart()
        ch.x, ch.y, ch.width, ch.height = 10 * mm, 8 * mm, 150 * mm, 42 * mm
        ch.data = [data["per_week"]]
        ch.categoryAxis.categoryNames = ["Sem. 1", "Sem. 2", "Sem. 3", "Sem. 4", "Sem. 5"]
        ch.bars[0].fillColor = brand
        ch.valueAxis.valueMin = 0
        ch.barWidth = 10
        d.add(ch)
        story.append(d)
    story.append(Paragraph("Publicações com melhor desempenho", h2))
    if data["top"]:
        rows = [["Data", "Publicação", "Curtidas", "Coment.", "Alcance"]]
        for m in data["top"]:
            rows.append([m.posted_at.strftime("%d/%m"), Paragraph((m.caption or "(sem legenda)")[:90], body),
                         _n(m.likes), _n(m.comments), _n(m.reach)])
        t2 = Table(rows, colWidths=[16 * mm, 98 * mm, 20 * mm, 18 * mm, 22 * mm], repeatRows=1)
        t2.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), brand), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                ("FONTSIZE", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                                ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8F0"))]))
        story.append(t2)
    else:
        story.append(Paragraph("Nenhuma publicação no período.", body))
    story += [Spacer(1, 16), Paragraph("Dados obtidos pela API oficial do Instagram (Meta). Métricas que a Meta não "
                                       "disponibiliza para a conta aparecem como “—”. Gerado por Axion Social em "
                                       f"{timezone.localtime():%d/%m/%Y %H:%M}.", small)]
    doc.build(story)
    return buf.getvalue()


def send_report(company, start=None, end=None, recipients=None):
    cfg, _ = ReportSettings.objects.get_or_create(company=company)
    start, end = (start, end) if start else previous_month()
    to = recipients or cfg.emails()
    if not to:
        raise ValueError("Cadastre ao menos um e-mail para receber o relatório.")
    pdf = build_pdf(company, start, end)
    period = f"{MONTHS[start.month - 1]}/{start.year}"
    msg = EmailMessage(
        subject=f"Relatório de Instagram · {company.trade_name} · {period}",
        body=(f"Olá!\n\nSegue em anexo o relatório de desempenho do Instagram de {company.trade_name} referente a "
              f"{period}.\n\nQualquer dúvida, é só responder este e-mail.\n\nAxion Social"),
        from_email=settings.DEFAULT_FROM_EMAIL, to=to)
    msg.attach(f"relatorio-{company.slug}-{start:%Y-%m}.pdf", pdf, "application/pdf")
    msg.send()
    cfg.last_sent_at = timezone.now()
    cfg.last_error = ""
    cfg.save(update_fields=["last_sent_at", "last_error"])
    return len(to)
