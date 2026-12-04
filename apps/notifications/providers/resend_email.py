"""Resend (transactional email), through their SDK. The sending domain must be verified in Resend
(SPF/DKIM records) before production."""

import resend
from django.conf import settings
from resend import exceptions as resend_errors

from apps.integrations import config

from .base import SendError

TRANSIENT = (resend_errors.RateLimitError, resend_errors.ApplicationError)


class ResendEmail:
    def send(self, to: str, subject: str, html: str, text: str, idempotency_key: str) -> str:
        resend.api_key = config.get("RESEND_API_KEY")
        params = {
            "from": config.get("RESEND_FROM"),
            "to": [to],
            "subject": subject,
            "html": html,
            "text": text,
            "reply_to": settings.SUPPORT_EMAIL,
        }
        try:
            sent = resend.Emails.send(params, {"idempotency_key": idempotency_key})
        except TRANSIENT as exc:
            raise SendError(f"Resend {type(exc).__name__}: {exc}") from exc
        except resend_errors.ResendError as exc:  # bad key, unverified domain, invalid address…
            raise SendError(f"Resend {type(exc).__name__}: {exc}", permanent=True) from exc
        except Exception as exc:  # network trouble inside the SDK
            raise SendError(f"Resend unreachable: {type(exc).__name__}") from exc
        return str(sent.get("id", "")) if isinstance(sent, dict) else str(getattr(sent, "id", ""))
