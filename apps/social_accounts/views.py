from django.conf import settings
from django.shortcuts import render

from apps.companies.mixins import company_required
from apps.instagram.oauth import facebook_redirect_uri, instagram_redirect_uri

from .models import SocialAccount


@company_required("publication.view")
def account_list(request):
    accounts = SocialAccount.objects.filter(company=request.company)
    return render(request, "social_accounts/list.html", {
        "accounts": accounts,
        "instagram_configured": bool((settings.INSTAGRAM_APP_ID and settings.INSTAGRAM_APP_SECRET)
                                     or (settings.FACEBOOK_APP_ID and settings.FACEBOOK_APP_SECRET)),
        "facebook_configured": bool(settings.INSTAGRAM_APP_ID and settings.FACEBOOK_APP_ID and settings.FACEBOOK_APP_SECRET),
        "page_login_configured": bool(settings.FACEBOOK_APP_ID and settings.FACEBOOK_LOGIN_PAGE_CONFIG_ID),
        "ig_redirect": instagram_redirect_uri(), "fb_redirect": facebook_redirect_uri(),
    })
