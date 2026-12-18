from celery import shared_task

from .cleanup import purge_expired_media


@shared_task
def purge_expired_media_task():
    """Apaga mídias usadas em publicações publicadas há mais de MEDIA_AUTO_DELETE_DAYS dias."""
    return purge_expired_media()
