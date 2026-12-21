from datetime import timedelta

from celery import shared_task
from django.utils import timezone


@shared_task
def purge_old_consultations(days=365):
    """Avaliações gratuitas de perfil ficam guardadas por 12 meses (Política de Privacidade)."""
    from .models import ProfileConsultation

    return ProfileConsultation.objects.filter(created_at__lt=timezone.now() - timedelta(days=days)).delete()[0]
