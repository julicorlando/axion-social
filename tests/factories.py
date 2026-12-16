from django.utils import timezone

from apps.accounts.models import User
from apps.companies.models import Company, Membership
from apps.media_library.models import MediaAsset
from apps.publications.models import Publication, PublicationMedia
from apps.social_accounts.models import SocialAccount

PASSWORD = "SenhaMuitoForte!2026"


def make_company(slug="empresa-a", **kw):
    return Company.objects.create(slug=slug, trade_name=kw.pop("trade_name", slug.title()), **kw)


def make_user(email, company=None, role="ADMINISTRADOR", **kw):
    u = User.objects.create_user(email=email, password=PASSWORD, full_name=kw.pop("full_name", "Pessoa Teste"), **kw)
    if company:
        Membership.objects.create(user=u, company=company, role=role)
    return u


def make_account(company, external_id="1784", **kw):
    return SocialAccount.objects.create(company=company, external_id=external_id, username=kw.pop("username", "conta"),
                                        access_token=kw.pop("access_token", "TOKEN-SECRETO"),
                                        token_obtained_at=timezone.now(),
                                        granted_scopes=["instagram_business_basic", "instagram_business_content_publish"],
                                        **kw)


def make_image(company, w=1080, h=1350):
    from django.core.files.base import ContentFile

    a = MediaAsset(company=company, original_name="foto.jpg", kind=MediaAsset.KIND_IMAGE, width=w, height=h,
                   size_bytes=1000, mime_type="image/jpeg")
    a.file.save("foto.jpg", ContentFile(b"fake"), save=False)
    a.save()
    return a


def make_publication(company, account=None, media=None, **kw):
    p = Publication.objects.create(company=company, social_account=account, title=kw.pop("title", "Post"),
                                   caption=kw.pop("caption", "Legenda de teste"), **kw)
    for i, m in enumerate(media or []):
        PublicationMedia.objects.create(publication=p, asset=m, position=i)
    return p
