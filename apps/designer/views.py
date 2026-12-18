import base64
import binascii
import json

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.companies.mixins import company_required
from apps.media_library.services import UploadError, create_asset_from_bytes

from .models import FORMATS, DesignProject

MAX_EXPORT = 15 * 1024 * 1024
MAX_THUMB = 400 * 1024


def _clean_thumbnail(value):
    """Aceita só uma data URL de imagem pequena (gerada pelo navegador a partir da 1ª página)."""
    if not isinstance(value, str) or len(value) > MAX_THUMB:
        return None
    if not value.startswith(("data:image/jpeg;base64,", "data:image/png;base64,", "data:image/webp;base64,")):
        return None
    try:
        base64.b64decode(value.split(",", 1)[1], validate=True)
    except (binascii.Error, ValueError):
        return None
    return value


@company_required("design.manage")
def project_list(request):
    qs = DesignProject.objects.filter(company=request.company).select_related("preview")
    templates = list(qs.filter(is_template=True))
    for t in templates:
        t.canvas_id = f"canvas-{t.pk}"
    pending = any(not t.thumbnail and not t.preview_id for t in templates)
    return render(request, "designer/list.html", {"projects": qs.filter(is_template=False), "templates": templates,
                                                  "formats": FORMATS, "pending_previews": pending})


@company_required("design.manage")
def editor(request, pk=None):
    if pk:
        project = get_object_or_404(DesignProject, pk=pk, company=request.company)
    else:
        fmt = request.GET.get("formato", "feed_quadrado")
        if fmt not in FORMATS:
            fmt = "feed_quadrado"
        name, w, h = FORMATS[fmt]
        project = DesignProject.objects.create(company=request.company, name=f"Nova arte — {name}", format=fmt,
                                               width=w, height=h, created_by=request.user)
        if tpl := request.GET.get("template"):
            src = DesignProject.objects.filter(company=request.company, pk=tpl, is_template=True).first()
            if src:
                project.canvas_json = src.canvas_json
                project.format, project.width, project.height = src.format, src.width, src.height
                project.save()
        return redirect("designer:edit", pk=project.pk)
    c = request.company
    brand = {"primary": c.primary_color, "secondary": c.secondary_color, "accent": c.accent_color,
             "dark": c.dark_color, "light": c.light_color, "heading": c.heading_font, "body": c.body_font,
             "name": c.trade_name, "logo": reverse("designer:logo") if c.logo else ""}
    return render(request, "designer/editor.html", {
        "project": project, "brand": brand, "canvas_json": project.canvas_json or {},
        "fonts": _editor_fonts(), "formats": FORMATS,
    })


def _editor_fonts():
    from django.contrib.staticfiles import finders

    path = finders.find("fonts/fonts.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (TypeError, OSError, ValueError):
        return {"Sans": ["Inter", "Montserrat", "Poppins"]}


@company_required("design.manage")
@require_POST
def save(request, pk):
    project = get_object_or_404(DesignProject, pk=pk, company=request.company)
    try:
        body = json.loads(request.body)
    except ValueError:
        return JsonResponse({"ok": False, "error": "JSON inválido."}, status=400)
    if len(request.body) > 10 * 1024 * 1024:
        return JsonResponse({"ok": False, "error": "Projeto muito grande."}, status=400)
    project.canvas_json = body.get("canvas") or {}
    project.name = (body.get("name") or project.name)[:150]
    if body.get("format") in FORMATS and body["format"] != project.format:
        project.format = body["format"]
        _, project.width, project.height = FORMATS[project.format]
    if "is_template" in body:
        project.is_template = bool(body["is_template"])
    if (thumb := _clean_thumbnail(body.get("thumbnail"))) is not None:
        project.thumbnail = thumb
    project.save()
    return JsonResponse({"ok": True})


@company_required("design.manage")
@require_POST
def export(request, pk):
    """Recebe uma ou várias páginas renderizadas (data URLs) e cria as mídias na biblioteca."""
    project = get_object_or_404(DesignProject, pk=pk, company=request.company)
    try:
        body = json.loads(request.body)
        images = body.get("images") or [body["image"]]
        decoded = []
        for img in images[:10]:
            header, b64 = img.split(",", 1)
            decoded.append(("png" if "png" in header else "jpg", base64.b64decode(b64)))
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error):
        return JsonResponse({"ok": False, "error": "Imagem inválida."}, status=400)
    if not decoded or any(len(d) > MAX_EXPORT for _, d in decoded):
        return JsonResponse({"ok": False, "error": "Imagem muito grande."}, status=400)
    assets = []
    try:
        for i, (ext, data) in enumerate(decoded, start=1):
            suffix = f"-{i}" if len(decoded) > 1 else ""
            assets.append(create_asset_from_bytes(request.company, data, f"{project.name[:60]}{suffix}.{ext}",
                                                  request.user, category="arte", title=project.name))
    except UploadError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    project.preview = assets[0]
    project.save(update_fields=["preview"])
    if len(assets) > 1:
        tipo = "CARROSSEL"
    elif project.format in ("stories", "capa_reels"):
        tipo = "STORY"
    else:
        tipo = "IMAGEM"
    ids = ",".join(str(a.pk) for a in assets)
    return JsonResponse({"ok": True, "assets": [a.pk for a in assets], "asset": assets[0].pk,
                         "publish_url": reverse("publications:create") + f"?midia={ids}&tipo={tipo}",
                         "detail_url": reverse("media_library:detail", args=[assets[0].uuid])})


@company_required("design.manage")
@require_POST
def project_action(request, pk, op):
    project = get_object_or_404(DesignProject, pk=pk, company=request.company)
    if op == "miniatura":
        try:
            thumb = _clean_thumbnail(json.loads(request.body).get("thumbnail"))
        except (ValueError, AttributeError):
            thumb = None
        if thumb is None:
            return JsonResponse({"ok": False, "error": "Miniatura inválida."}, status=400)
        DesignProject.objects.filter(pk=project.pk).update(thumbnail=thumb)  # não mexe na data de edição
        return JsonResponse({"ok": True})
    if op == "duplicar":
        project.pk = None
        project.name = f"{project.name} (cópia)"[:150]
        project.is_template = False
        project.save()
        return redirect("designer:edit", pk=project.pk)
    if op == "excluir":
        project.delete()
        messages.success(request, "Projeto excluído.")
    return redirect("designer:list")


@company_required("design.manage")
def company_logo(request):
    from django.http import FileResponse, Http404

    if not request.company.logo:
        raise Http404
    return FileResponse(request.company.logo.open("rb"))
