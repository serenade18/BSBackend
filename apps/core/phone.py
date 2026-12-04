"""Kenyan mobile numbers. Same rules as the frontend's normalizePhone() in src/lib/checkout.ts."""

import re

_SEPARATORS = re.compile(r"[\s()-]")
_KENYAN_MOBILE = re.compile(r"^(?:\+?254|0)?([17][0-9]{8})$")


def normalize_phone(value: object) -> str | None:
    """'0712 345 678', '0110…', '712…', '+254 7…', '2547…' -> '2547XXXXXXXX' (12 digits), else None."""
    if not isinstance(value, str):
        return None
    match = _KENYAN_MOBILE.match(_SEPARATORS.sub("", value))
    return f"254{match.group(1)}" if match else None


def mask(phone: str | None) -> str:
    """For logs: '254712345678' -> '2547****678'. Never log a full number."""
    if not phone:
        return ""
    if len(phone) < 8:
        return "****"
    return f"{phone[:4]}****{phone[-3:]}"
