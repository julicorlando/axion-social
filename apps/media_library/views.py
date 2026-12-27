import mimetypes

from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.paginator import Paginator
from django.db.models import ProtectedError, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST

from apps.audit.services import log_action
from apps.companies.mixins import company_required

from .forms import AssetEditForm, FolderForm
from .models import MediaAsset, MediaFolder, MediaTag
from .services import UploadError, create_asset, resolve_signed_token


def asset_json(a):
    return {
        "id": a.pk, "uuid": str(a.uuid), "name": str(a), "kind": a.kind, "width": a.width, "height": a.height,
        "duration": a.duration_seconds, "size": a.size_bytes,
        "thumb": reverse("media_library:file", args=[a.uuid, "thumb"]),
        "url": reverse("media_library:file", args=[a.uuid, "original"]),
    }


@company_required("media.view")
def library(request):
    company = request.company
    trash = request.GET.get("lixeira") == "1"
    qs = MediaAsset.objects.filter(company=company)
    qs = qs.trashed() if trash else qs.alive()
    folder = None
    if fid := request.GET.get("pasta"):
        folder = get_object_or_404(MediaFolder, pk=fid, company=company)
        qs = qs.filter(folder=folder)
    if kind := request.GET.get("tipo"):
        qs = qs.filter(kind=kind)
    if cat := request.GET.get("categoria"):
        qs = qs.filter(category=cat)
    if tag := request.GET.get("tag"):
        qs = qs.filter(tags__name=tag)
    if request.GET.get("favoritos") == "1":
        qs = qs.filter(is_favorite=True)
    if q := request.GET.get("q", "").strip():
        qs = qs.filter(Q(original_name__icontains=q) | Q(title__icontains=q) | Q(tags__name__icontains=q))
    qs = qs.distinct().select_related("uploaded_by")
    if request.GET.get("formato") == "json":
        return JsonResponse({"results": [asset_json(a) for a in qs[:200]]})
    page = Paginator(qs, 36).get_page(request.GET.get("page"))
    used = MediaAsset.storage_used(company)
    return render(request, "media_library/library.html", {
        "auto_delete_days": getattr(settings, "MEDIA_AUTO_DELETE_DAYS", 0),
        "page": page, "folders": MediaFolder.objects.filter(company=company), "folder": folder, "trash": trash,
        "tags": MediaTag.objects.filter(company=company), "folder_form": FolderForm(),
        "storage_used": used, "storage_limit": company.storage_limit_bytes,
        "storage_pct": min(100, round(used * 100 / company.storage_limit_bytes)) if company.storage_limit_bytes else 0,
        "kinds": MediaAsset.KIND_CHOICES, "categories": MediaAsset.CATEGORY_CHOICES,
    })


@company_required("media.manage")
@require_POST
def upload(request):
    company = request.company
    folder = None
    if fid := request.POST.get("folder"):
        folder = get_object_or_404(MediaFolder, pk=fid, company=company)
    created, errors = [], []
    for f in request.FILES.getlist("files"):
        try:
            created.append(create_asset(company, f, request.user, folder=folder,
                                        category=request.POST.get("category", "geral")))
        except UploadError as exc:
            errors.append(f"{f.name}: {exc}")
    if created:
        log_action("media.uploaded", request=request, data={"count": len(created)})
    if request.headers.get("Accept", "").startswith("application/json") or request.headers.get("X-Requested-With"):
        return JsonResponse({"created": [asset_json(a) for a in created], "errors": errors},
                            status=201 if created else 400)
    for e in errors:
        messages.error(request, e)
    if created:
        messages.success(request, f"{len(created)} arquivo(s) enviado(s).")
    return redirect(request.POST.get("next") or "media_library:list")


@company_required("media.manage")
@require_POST
def import_url(request):
    from .services import import_from_url

    company = request.company
    folder = None
    if fid := request.POST.get("folder"):
        folder = get_object_or_404(MediaFolder, pk=fid, company=company)
    try:
        asset = import_from_url(company, request.POST.get("url"), request.user, folder=folder,
                                category=request.POST.get("category", "geral"))
    except UploadError as exc:
        messages.error(request, str(exc))
        return redirect(request.POST.get("next") or "media_library:list")
    log_action("media.imported_url", request=request, obj=asset)
    messages.success(request, "Arquivo importado do link.")
    return redirect("media_library:detail", uuid=asset.uuid)


@company_required("media.view")
def detail(request, uuid):
    asset = get_object_or_404(MediaAsset, uuid=uuid, company=request.company)
    form = AssetEditForm(request.POST or None, instance=asset, company=request.company)
    if request.method == "POST":
        from apps.companies.roles import user_can

        if not user_can(request, "media.manage"):
            raise Http404
        if form.is_valid():
            form.save()
            messages.success(request, "Mídia atualizada.")
            return redirect("media_library:detail", uuid=asset.uuid)
    usages = asset.usages.select_related("publication")
    return render(request, "media_library/detail.html", {"asset": asset, "form": form, "usages": usages})


@company_required("media.manage")
@require_POST
def action(request, uuid, op):
    asset = get_object_or_404(MediaAsset, uuid=uuid, company=request.company)
    if op == "favoritar":
        asset.is_favorite = not asset.is_favorite
        asset.save(update_fields=["is_favorite"])
    elif op == "lixeira":
        asset.deleted_at = timezone.now()
        asset.save(update_fields=["deleted_at"])
        messages.success(request, "Arquivo movido para a lixeira.")
    elif op == "restaurar":
        asset.deleted_at = None
        asset.save(update_fields=["deleted_at"])
        messages.success(request, "Arquivo restaurado.")
    elif op == "excluir":
        if asset.deleted_at is None:
            messages.error(request, "Mova o arquivo para a lixeira antes de excluir.")
        else:
            try:
                files = [asset.file, asset.publish_file, asset.thumbnail]
                asset.delete()
                for f in files:
                    if f:
                        f.delete(save=False)
                log_action("media.deleted", request=request, data={"name": asset.original_name})
                messages.success(request, "Arquivo excluído definitivamente.")
            except ProtectedError:
                messages.error(request, "Este arquivo está vinculado a publicações e não pode ser excluído.")
        return redirect(f"{reverse('media_library:list')}?lixeira=1")
    else:
        raise Http404
    if request.headers.get("X-Requested-With"):
        return JsonResponse({"ok": True, "favorite": asset.is_favorite})
    return redirect(request.POST.get("next") or "media_library:list")


@company_required("media.manage")
@require_POST
def folder_create(request):
    form = FolderForm(request.POST)
    if form.is_valid():
        MediaFolder.objects.get_or_create(company=request.company, parent=None, name=form.cleaned_data["name"])
        messages.success(request, "Pasta criada.")
    return redirect("media_library:list")


@company_required()
@cache_control(private=True, no_store=True)
def serve_file(request, uuid, variant):
    """Entrega mídias da empresa ou prévias de publicações que o usuário pode ver."""
    from apps.companies.roles import user_can
    from apps.publications.selectors import visible_publications

    asset = get_object_or_404(MediaAsset, uuid=uuid, company=request.company)
    if not user_can(request, "media.view"):
        # Aprovadores e clientes podem revisar a mídia de uma publicação visível,
        # mas não podem acessar outros arquivos da biblioteca pelo UUID.
        if not user_can(request, "publication.view") or not visible_publications(request).filter(
            Q(media_items__asset=asset) | Q(cover_asset=asset)
        ).exists():
            raise Http404
    field = {"original": asset.file, "thumb": asset.thumbnail or asset.file,
             "publish": asset.publish_file or asset.file}.get(variant)
    if not field:
        raise Http404
    ctype = mimetypes.guess_type(field.name)[0] or "application/octet-stream"
    resp = FileResponse(field.open("rb"), content_type=ctype)
    if request.GET.get("download"):
        resp["Content-Disposition"] = f'attachment; filename="{asset.original_name}"'
    return resp


@cache_control(public=False, max_age=600)
def signed_file(request, token):
    """URL temporária e assinada consumida pelos servidores da Meta."""
    try:
        asset, variant = resolve_signed_token(token)
    except signing.BadSignature as exc:
        raise Http404 from exc
    if asset is None:
        raise Http404
    field = asset.publish_file if (variant == "publish" and asset.publish_file) else asset.file
    ctype = mimetypes.guess_type(field.name)[0] or "application/octet-stream"
    resp = FileResponse(field.open("rb"), content_type=ctype)
    resp["X-Robots-Tag"] = "noindex"
    return resp
