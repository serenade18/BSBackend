from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def send_due_task() -> int:
    """Every 5 minutes (Beat): alerts whose product came into stock or dropped in price."""
    return services.send_due()
