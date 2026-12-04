"""Read the keys: the value saved in /admin, else the Django setting (from the server's .env).

    from apps.integrations import config
    config.get("PAYSTACK_SECRET_KEY")

Secrets are encrypted with a key derived from SECRET_KEY (or CONFIG_ENCRYPTION_KEY when set). If that key
changes, saved secrets can't be read: they fall back to .env and /admin asks for them again.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction

from .models import ConfigValue
from .registry import KEYS


def _fernet() -> Fernet:
    secret = getattr(settings, "CONFIG_ENCRYPTION_KEY", "") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"bigstore-config:{secret}".encode()).digest()))


def _decode(key: str, stored: str) -> str | None:
    if KEYS[key].kind != "secret":
        return stored
    try:
        return _fernet().decrypt(stored.encode()).decode()
    except InvalidToken:
        return None  # saved under another encryption key


def saved() -> dict[str, str | None]:
    """Values saved in /admin (None for a secret that can no longer be read)."""
    return {c.key: _decode(c.key, c.value) for c in ConfigValue.objects.filter(key__in=KEYS)}


def get(name: str) -> str:
    """The value to use now: saved in /admin, else the setting."""
    row = ConfigValue.objects.filter(key=name).first() if name in KEYS else None
    value = _decode(name, row.value) if row else None
    return value if value else getattr(settings, name, "")


def source(name: str, saved_values: dict[str, str | None]) -> str:
    """Where the value in use comes from: admin, env, or none (unreadable counts as env/none)."""
    if saved_values.get(name):
        return "admin"
    return "env" if getattr(settings, name, "") else "none"


@transaction.atomic
def save(changes: dict[str, str | None], user=None) -> None:
    """Set keys (None or "" removes the /admin value, so the setting applies again)."""
    for name, value in changes.items():
        value = (value or "").strip()
        if not value:
            ConfigValue.objects.filter(key=name).delete()
            continue
        stored = _fernet().encrypt(value.encode()).decode() if KEYS[name].kind == "secret" else value
        ConfigValue.objects.update_or_create(key=name, defaults={"value": stored, "updated_by": user})
    if "GOOGLE_ANALYTICS_ID" in changes:
        from apps.catalog import cache

        transaction.on_commit(cache.clear)  # /api/site/ carries the ID and is cached
