"""Aplica um pacote de conteúdo (JSON) às publicações de uma empresa.

Para cada publicação do pacote: atualiza legenda, hashtags e texto alternativo, gera novas artes
a partir das fotos das artes atuais (``apps.designer.render``), anexa as novas artes e remove a
sinalização de conteúdo gerado por IA. As artes antigas continuam na biblioteca de mídia.

Formato do pacote::

    {"empresa": "applanner", "pasta": "Artes revisadas",
     "publicacoes": [{"uuid": "...", "nicho": "barbearia", "legenda": "...", "hashtags": "...",
                      "alt": "...", "slides": [{"origem": 18, "molde": "auto", "titulo": "...",
                                                 "destaque": "...", "texto": "...", "cta": "..."}]}]}
"""
import json
from pathlib import Path

import httpx
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image

from apps.companies.models import Company
from apps.designer import render
from apps.media_library.models import MediaAsset, MediaFolder
from apps.media_library.services import create_asset_from_bytes, signed_media_url
from apps.publications import services as pub_services
from apps.publications.models import Publication


class Command(BaseCommand):
    help = "Aplica um pacote de conteúdo (legendas + artes geradas) às publicações."

    def add_arguments(self, parser):
        src = parser.add_mutually_exclusive_group(required=True)
        src.add_argument("--url", help="URL de um JSON com o pacote")
        src.add_argument("--arquivo", help="Caminho de um JSON com o pacote")
        parser.add_argument("--previa", type=int, default=0,
                            help="Só gera as artes das N primeiras publicações e mostra links temporários")
        parser.add_argument("--somente", default="", help="UUIDs separados por vírgula")
        parser.add_argument("--forcar", action="store_true", help="Refaz mesmo publicações já processadas")

    def handle(self, *args, **opts):
        data = self._load(opts)
        company = Company.objects.filter(slug=data.get("empresa", "")).first() or Company.objects.order_by("pk").first()
        if company is None:
            raise CommandError("Empresa não encontrada.")
        folder, _ = MediaFolder.objects.get_or_create(company=company, parent=None,
                                                      name=data.get("pasta", "Artes revisadas")[:100])
        only = {u.strip() for u in opts["somente"].split(",") if u.strip()}
        items = [i for i in data["publicacoes"] if not only or i["uuid"] in only]
        if opts["previa"]:
            items = items[: opts["previa"]]
        self._last_logo = self._find_logo(company, data["publicacoes"])
        done = skipped = 0
        for item in items:
            pub = Publication.objects.filter(company=company, uuid=item["uuid"]).first()
            if pub is None:
                self.stderr.write(f"Publicação {item['uuid']} não encontrada.")
                continue
            if not opts["previa"] and not pub.is_editable:
                self.stdout.write(f"#{pub.pk} ignorada ({pub.get_status_display()}).")
                skipped += 1
                continue
            marker = f"v2-{pub.pk}-"
            if not opts["forcar"] and not opts["previa"] and pub.media_items.filter(
                    asset__original_name__startswith=marker).exists():
                skipped += 1
                continue
            assets = self._render(company, folder, pub, item, marker, preview=bool(opts["previa"]))
            if opts["previa"]:
                for a in assets:
                    self.stdout.write(f"#{pub.pk} {a.original_name} {signed_media_url(a, 'original')}")
                continue
            with transaction.atomic():
                pub.caption = item.get("legenda", pub.caption)
                pub.hashtags = item.get("hashtags", pub.hashtags)
                pub.first_comment = item.get("primeiro_comentario", pub.first_comment)
                pub.alt_text = item.get("alt", pub.alt_text)[:1000]
                pub.title = (item.get("titulo") or item["slides"][0]["titulo"])[:200]
                pub.is_ai_generated = False
                pub.save()
                pub_services.set_media(pub, [a.pk for a in assets])
                pub_services.record(pub, "conteudo_revisado", None, message="Legenda e artes revisadas (pacote)")
            done += 1
            self.stdout.write(f"#{pub.pk} ok ({len(assets)} arte(s)).")
        self.stdout.write(self.style.SUCCESS(f"Concluído: {done} atualizada(s), {skipped} ignorada(s)."))

    def _load(self, opts):
        try:
            if opts["url"]:
                resp = httpx.get(opts["url"], timeout=30, follow_redirects=True)
                resp.raise_for_status()
                return resp.json()
            return json.loads(Path(opts["arquivo"]).read_text(encoding="utf-8"))
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise CommandError(f"Não foi possível ler o pacote: {exc}") from exc

    def _find_logo(self, company, items, tries=20):
        for item in items:
            for slide in item.get("slides", []):
                if slide.get("molde", "auto") != "auto" or tries <= 0:
                    continue
                tries -= 1
                src = MediaAsset.objects.filter(company=company, pk=slide.get("origem")).first()
                if not src:
                    continue
                src.file.open("rb")
                with Image.open(src.file) as im:
                    _, logo = render.extract_photo(im)
                src.file.close()
                if logo is not None:
                    return logo
        return None

    def _render(self, company, folder, pub, item, marker, preview):
        theme = render.THEMES.get(item.get("nicho", "geral"), render.THEMES["geral"])
        slides = item["slides"]
        out = []
        for idx, slide in enumerate(slides, start=1):
            src = MediaAsset.objects.get(company=company, pk=slide["origem"])
            src.file.open("rb")
            with Image.open(src.file) as im:
                photo, logo = render.extract_photo(im, slide.get("molde", "auto"))
            src.file.close()
            if logo is None:  # reaproveita o logotipo encontrado numa arte anterior
                logo = getattr(self, "_last_logo", None)
            else:
                self._last_logo = logo
            if pub.post_type == "STORY":
                data = render.render_story(photo, logo, slide, theme)
            else:
                data = render.render_feed(photo, logo, slide, theme, idx, len(slides))
            name = f"{'previa-' if preview else ''}{marker}{idx}.jpg"
            out.append(create_asset_from_bytes(company, data, name, None, category="arte",
                                               title=slide.get("titulo", "")[:150]))
            if folder:
                out[-1].folder = folder
                out[-1].save(update_fields=["folder"])
        return out
