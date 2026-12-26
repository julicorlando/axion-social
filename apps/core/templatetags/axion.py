from django import template
from django.utils.html import format_html

register = template.Library()


@register.filter
def metric(value, suffix=""):
    """Formata métricas. None = indisponível (nunca exibe zero falso)."""
    if value is None or value == "":
        return format_html('<span class="text-sm font-medium text-slate-400" title="{}">Indisponível</span>',
                           "Métrica não disponibilizada pela API")
    try:
        num = float(value)
    except (TypeError, ValueError):
        return value
    if num.is_integer():
        txt = f"{int(num):,}".replace(",", ".")
    else:
        txt = f"{num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{txt}{suffix}"


@register.filter
def signed(value):
    if value is None:
        return "—"
    return f"+{value}" if value > 0 else str(value)


@register.filter
def brl(value):
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return value
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@register.filter
def brl_opt(value):
    """Como brl, mas None vira "—" (sem dado não é R$ 0,00)."""
    return "—" if value is None or value == "" else brl(value)


@register.filter
def percent_of(value, total):
    try:
        return min(100, round(float(value) * 100 / float(total)))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0


@register.simple_tag
def status_badge(pub):
    c = pub.status_color
    return format_html('<span class="badge" style="background:{}1f;color:{}"><span class="h-1.5 w-1.5 rounded-full" '
                       'style="background:{}"></span>{}</span>', c, c, c, pub.get_status_display())


@register.filter
def simple_markdown(text):
    """Markdown mínimo e seguro (escapa HTML): ##, **negrito**, listas."""
    import re

    from django.utils.html import escape
    from django.utils.safestring import mark_safe

    out, in_ul, in_ol = [], False, False
    for raw in (text or "").splitlines():
        line = escape(raw.rstrip())
        line = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line)
        line = re.sub(r"\*(.+?)\*", r"<em>\1</em>", line)
        # [texto](/caminho) ou [texto](https://...) — só links relativos ou https
        line = re.sub(r"\[([^\]]+)\]\((/[^)\s]*|https://[^)\s]+)\)",
                      r'<a href="\2" class="text-axion underline">\1</a>', line)
        ul, ol = re.match(r"^[-•]\s+(.*)", line), re.match(r"^\d+\.\s+(.*)", line)
        if not ul and in_ul:
            out.append("</ul>")
            in_ul = False
        if not ol and in_ol:
            out.append("</ol>")
            in_ol = False
        if ul:
            if not in_ul:
                out.append('<ul class="list-disc space-y-1 pl-6">')
                in_ul = True
            out.append(f"<li>{ul.group(1)}</li>")
        elif ol:
            if not in_ol:
                out.append('<ol class="list-decimal space-y-1 pl-6">')
                in_ol = True
            out.append(f"<li>{ol.group(1)}</li>")
        elif line.startswith("### "):
            out.append(f'<h3 class="mt-6 text-lg font-bold">{line[4:]}</h3>')
        elif line.startswith("## "):
            out.append(f'<h2 class="mt-8 text-xl font-bold">{line[3:]}</h2>')
        elif line.strip():
            out.append(f'<p class="mt-3">{line}</p>')
    if in_ul:
        out.append("</ul>")
    if in_ol:
        out.append("</ol>")
    return mark_safe("\n".join(out))


@register.inclusion_tag("components/live_badge.html", takes_context=True)
def live_badge(context):
    from apps.analytics.realtime import last_sync

    company = getattr(context.get("request"), "company", None)
    if context.get("dashboard_profile_only"):
        account = context.get("account")
        return {"last": last_sync(company, account) if company and account else None,
                "profile_only": True}
    return {"last": last_sync(company) if company else None}



@register.simple_tag
def media_url(asset, variant="original"):
    """URL da mídia da biblioteca para telas logadas (o arquivo em disco não é público)."""
    if not asset:
        return ""
    from django.urls import reverse

    return reverse("media_library:file", args=[asset.uuid, variant])


@register.simple_tag
def signed_media(asset, variant="original"):
    """URL assinada e temporária da mídia, para páginas públicas (aprovação, página da campanha)."""
    if not asset:
        return ""
    from apps.media_library.services import signed_media_url

    return signed_media_url(asset, variant)
