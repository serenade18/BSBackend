import logging

from celery import shared_task
from django.utils import timezone

from .models import NotificationLog
from .providers import SendError, get_email_sender, get_sms_sender

logger = logging.getLogger(__name__)
MAX_RETRIES = 3


def _deliver(log: NotificationLog, payload: dict) -> str:
    if log.channel == NotificationLog.Channel.SMS:
        return get_sms_sender().send(payload["to"], payload["text"])
    return get_email_sender().send(payload["to"], payload["subject"], payload["html"], payload["text"], log.key)


@shared_task(bind=True, max_retries=MAX_RETRIES, ignore_result=True)
def send_notification(self, log_id: int, payload: dict) -> None:
    """Send one SMS or email. Up to 3 retries with exponential backoff (30 s, 60 s, 120 s), except for
    problems a retry can't fix (bad credentials, invalid sender ID or number)."""
    log = NotificationLog.objects.filter(pk=log_id).first()
    if log is None or log.status == NotificationLog.Status.SENT:
        return
    log.attempts += 1
    try:
        provider_id = _deliver(log, payload)
    except SendError as exc:
        log.error = str(exc)[:500]
        if exc.permanent or self.request.retries >= MAX_RETRIES:
            log.status = NotificationLog.Status.FAILED
            log.save(update_fields=["attempts", "error", "status", "updated_at"])
            logger.error("%s %s to %s failed: %s", log.channel, log.template, log.to, log.error)
            return
        log.save(update_fields=["attempts", "error", "updated_at"])
        logger.warning("%s %s to %s: %s; retrying", log.channel, log.template, log.to, log.error)
        raise self.retry(exc=exc, countdown=30 * 2**self.request.retries) from exc
    log.status = NotificationLog.Status.SENT
    log.provider_id = provider_id[:120]
    log.sent_at = timezone.now()
    log.error = ""
    log.save(update_fields=["attempts", "status", "provider_id", "sent_at", "error", "updated_at"])
    logger.info("%s %s sent to %s", log.channel, log.template, log.to)
