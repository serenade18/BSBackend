"""SMS_BACKEND=console|onfon and EMAIL_BACKEND_NAME=console|resend pick the senders."""

from apps.integrations import config

from .base import EmailSender, SendError, SmsSender

__all__ = ["SendError", "get_email_sender", "get_sms_sender"]


def get_sms_sender() -> SmsSender:
    if config.get("SMS_BACKEND") == "onfon":
        from .onfon import OnfonSms

        return OnfonSms()
    from .console import ConsoleSms

    return ConsoleSms()


def get_email_sender() -> EmailSender:
    if config.get("EMAIL_BACKEND_NAME") == "resend":
        from .resend_email import ResendEmail

        return ResendEmail()
    from .console import ConsoleEmail

    return ConsoleEmail()
