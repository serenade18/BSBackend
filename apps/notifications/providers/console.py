"""Development senders: print the message to the log instead of sending it."""

import logging
import uuid

from apps.core.phone import mask

logger = logging.getLogger("apps.notifications.console")


class ConsoleSms:
    def send(self, phone: str, text: str) -> str:
        logger.info("SMS to %s: %s", mask(phone), text)
        return f"console-{uuid.uuid4().hex[:12]}"


class ConsoleEmail:
    def send(self, to: str, subject: str, html: str, text: str, idempotency_key: str) -> str:
        local, _, domain = to.partition("@")
        logger.info("Email to %s***@%s: %s\n%s", local[:1], domain, subject, text)
        return f"console-{uuid.uuid4().hex[:12]}"
