from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("contas", views.SocialAccountViewSet, basename="contas")
router.register("campanhas", views.CampaignViewSet, basename="campanhas")
router.register("midias", views.MediaAssetViewSet, basename="midias")
router.register("publicacoes", views.PublicationViewSet, basename="publicacoes")

urlpatterns = router.urls
