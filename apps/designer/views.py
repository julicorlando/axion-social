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


@company_required("design.manage")
def project_list(request):
    qs = DesignProject.objects.filter(company=request.company).select_related("preview")
    return render(request, "designer/list.html", {"projects": qs.filter(is_template=False),
                                                  "templates": qs.filter(is_template=True), "formats": FORMATS})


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
        "project": project, "brand_json": json.dumps(brand), "canvas_json": json.dumps(project.canvas_json or {}),
    })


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
    if "is_template" in body:
        project.is_template = bool(body["is_template"])
    project.save()
    return JsonResponse({"ok": True})


@company_required("design.manage")
@require_POST
def export(request, pk):
    project = get_object_or_404(DesignProject, pk=pk, company=request.company)
    try:
        body = json.loads(request.body)
        header, b64 = body["image"].split(",", 1)
        data = base64.b64decode(b64)
    except (ValueError, KeyError, binascii.Error):
        return JsonResponse({"ok": False, "error": "Imagem inválida."}, status=400)
    if len(data) > MAX_EXPORT:
        return JsonResponse({"ok": False, "error": "Imagem muito grande."}, status=400)
    ext = "png" if "png" in header else "jpg"
    try:
        asset = create_asset_from_bytes(request.company, data, f"{project.name[:60]}.{ext}", request.user,
                                        category="arte", title=project.name)
    except UploadError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    project.preview = asset
    project.save(update_fields=["preview"])
    return JsonResponse({"ok": True, "asset": asset.pk,
                         "publish_url": reverse("publications:create") + f"?midia={asset.pk}",
                         "detail_url": reverse("media_library:detail", args=[asset.uuid])})


@company_required("design.manage")
@require_POST
def project_action(request, pk, op):
    project = get_object_or_404(DesignProject, pk=pk, company=request.company)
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
