"""Password rules, worded like the frontend (src/lib/auth.ts)."""

import re

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError

WEAK_PASSWORD = "Use at least 8 characters with a letter and a number."
COMMON_PASSWORD = "That password is too easy to guess. Choose a less common one."


class LetterAndNumberValidator:
    def validate(self, password, user=None):
        if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
            raise ValidationError(WEAK_PASSWORD, code="password_weak")

    def get_help_text(self):
        return WEAK_PASSWORD


class CommonPasswordValidator(password_validation.CommonPasswordValidator):
    def validate(self, password, user=None):
        try:
            super().validate(password, user)
        except ValidationError as exc:
            raise ValidationError(COMMON_PASSWORD, code="password_too_common") from exc

    def get_help_text(self):
        return COMMON_PASSWORD


def first_password_problem(password: str, user=None) -> str | None:
    """The first failing rule's message (the frontend shows one message per field), or None."""
    try:
        password_validation.validate_password(password, user)
    except ValidationError as exc:
        return exc.messages[0]
    return None
