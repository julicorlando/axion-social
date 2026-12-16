from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("", include("apps.core.urls")),
    path("", include("apps.accounts.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("empresas/", include("apps.companies.urls")),
    path("integracoes/", include("apps.social_accounts.urls")),
    path("integracoes/", include("apps.instagram.urls")),
    path("", include("apps.instagram.public_urls")),
    path("midias/", include("apps.media_library.urls")),
    path("campanhas/", include("apps.campaigns.urls")),
    path("publicacoes/", include("apps.publications.urls")),
    path("calendario/", include("apps.calendar_editorial.urls")),
    path("editor/", include("apps.designer.urls")),
    path("relatorios/", include("apps.analytics.urls")),
    path("atendimento/", include("apps.inbox.urls")),
    path("ia/", include("apps.artificial_intelligence.urls")),
    path("notificacoes/", include("apps.notifications.urls")),
    path("planos/", include("apps.subscriptions.urls")),
    path("configuracoes/", include("apps.system_settings.urls")),
    path("auditoria/", include("apps.audit.urls")),
    path("api/v1/", include("apps.api.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    path("mcp/", include("apps.mcp_server.urls")),
    path("django-admin/", admin.site.urls),
]

handler403 = "apps.core.views.error_403"
handler404 = "apps.core.views.error_404"
handler500 = "apps.core.views.error_500"
