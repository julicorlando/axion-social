from celery import shared_task


@shared_task
def purge_old_deletion_records():
    from .deletion import purge_old_records

    return purge_old_records()
