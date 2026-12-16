"""Markdown simples e seguro (títulos, listas, negrito, itálico) para o texto gerado pela IA."""
import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()


def _inline(text):
    text = escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", text)
    return text


def md_to_html(text, *, h2="mt-6 mb-2 text-lg font-bold", h3="mt-4 mb-1 font-bold"):
    out, lst = [], None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        m_ul = re.match(r"^\s*[-*•]\s+(.*)", line)
        m_ol = re.match(r"^\s*\d+[.)]\s+(.*)", line)
        kind = "ul" if m_ul else "ol" if m_ol else None
        if lst and kind != lst:
            out.append(f"</{lst}>")
            lst = None
        if kind:
            if not lst:
                cls = "list-disc" if kind == "ul" else "list-decimal"
                out.append(f'<{kind} class="{cls} space-y-1 pl-5">')
                lst = kind
            out.append(f"<li>{_inline((m_ul or m_ol).group(1))}</li>")
        elif m := re.match(r"^\s*(#{1,6})\s+(.*)", line):
            tag, cls = ("h2", h2) if len(m.group(1)) <= 2 else ("h3", h3)
            out.append(f'<{tag} class="{cls}">{_inline(m.group(2))}</{tag}>')
        elif line.strip():
            out.append(f'<p class="my-2">{_inline(line)}</p>')
    if lst:
        out.append(f"</{lst}>")
    return "\n".join(out)


@register.filter
def markdown(text):
    return mark_safe(md_to_html(text))  # noqa: S308 — conteúdo escapado antes de aplicar a marcação
