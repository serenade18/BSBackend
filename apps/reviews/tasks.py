from celery import shared_task

from . import services


@shared_task(ignore_result=True)
def ask_due_task() -> int:
    """Every hour (Beat): emails buyers a few days after delivery, asking them to rate what they bought."""
    return services.ask_due()
