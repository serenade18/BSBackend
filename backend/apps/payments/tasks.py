from celery import shared_task

from . import services
from .models import Payment


@shared_task(ignore_result=True)
def confirm_payment_task(payment_id: int) -> None:
    payment = Payment.objects.filter(pk=payment_id).first()
    if payment:
        services.confirm_payment(payment)


@shared_task(ignore_result=True)
def sweep_sasapay_task() -> int:
    """Every minute (Beat): M-Pesa payments with no callback."""
    return services.sweep_sasapay()


@shared_task(ignore_result=True)
def sweep_paystack_task() -> int:
    """Every 5 minutes (Beat): card payments the buyer never finished."""
    return services.sweep_paystack()
