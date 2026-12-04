# ruff: noqa: E501  (one line per key reads best)
"""Every key an administrator can set in /admin (Settings & configuration), grouped by service.

Each key has the same name as its Django setting. A value saved in /admin wins; an empty one falls back to
the setting (the server's .env), so a fresh install keeps working from .env alone.
"""

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Key:
    name: str
    label: str
    kind: str = "text"  # text | secret | choice | url
    hint: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    pattern: str = ""  # a regex the value must match
    pattern_message: str = ""


@dataclass(frozen=True)
class Group:
    id: str
    label: str
    description: str
    keys: tuple[Key, ...] = field(default_factory=tuple)


GROUPS: tuple[Group, ...] = (
    Group("payments", "Payments", "Whether checkout takes real payments.", (
        Key("PAYMENTS_BACKEND", "Payment mode", "choice", "Test takes no money: every payment succeeds.",
            (("fake", "Test (no real payments)"), ("live", "Live (SasaPay and Paystack)"))),
    )),
    Group("sasapay", "SasaPay", "M-Pesa payments through SasaPay.", (
        Key("SASAPAY_BASE_URL", "API address", "url", "https://sandbox.sasapay.app/api for testing, the live address for real payments."),
        Key("SASAPAY_CLIENT_ID", "Client ID"),
        Key("SASAPAY_CLIENT_SECRET", "Client secret", "secret"),
        Key("SASAPAY_MERCHANT_CODE", "Merchant code"),
        Key("SASAPAY_MPESA_NETWORK_CODE", "M-Pesa network code", hint="63902 for Safaricom M-Pesa."),
        Key("SASAPAY_CALLBACK_TOKEN", "Callback token", "secret", "A long random string; part of the address SasaPay calls back."),
    )),
    Group("paystack", "Paystack", "Card payments through Paystack.", (
        Key("PAYSTACK_SECRET_KEY", "Secret key", "secret", "sk_live_… for real payments, sk_test_… for testing.",
            pattern=r"^sk_(live|test)_\S+$", pattern_message="Use the secret key from Paystack, starting sk_live_ or sk_test_."),
    )),
    Group("resend", "Resend", "Order and account emails.", (
        Key("EMAIL_BACKEND_NAME", "Email sending", "choice", "Off writes emails to the server log instead of sending them.",
            (("console", "Off (server log only)"), ("resend", "Send with Resend"))),
        Key("RESEND_API_KEY", "API key", "secret", pattern=r"^re_\S+$", pattern_message="Use the API key from Resend, starting re_."),
        Key("RESEND_FROM", "Send from", hint="Like Bigstore <orders@bigstore.co.ke>; the domain must be verified in Resend."),
    )),
    Group("onfon", "Onfon", "Order and delivery text messages.", (
        Key("SMS_BACKEND", "Text messages", "choice", "Off writes texts to the server log instead of sending them.",
            (("console", "Off (server log only)"), ("onfon", "Send with Onfon"))),
        Key("ONFON_BASE_URL", "API address", "url"),
        Key("ONFON_API_KEY", "API key", "secret"),
        Key("ONFON_CLIENT_ID", "Client ID"),
        Key("ONFON_SENDER_ID", "Sender ID", hint="The name texts come from, as approved by Onfon."),
        Key("ONFON_ACCESS_KEY", "Access key", "secret", "Only if your Onfon account uses the AccessKey header."),
    )),
    Group("google", "Google", "Analytics on the store, and signing in with Google.", (
        Key("GOOGLE_ANALYTICS_ID", "Analytics measurement ID", hint="Like G-ABC123XYZ. Leave empty for no analytics.",
            pattern=r"^G-[A-Z0-9]+$", pattern_message="Use the measurement ID from Google Analytics, like G-ABC123XYZ."),
        Key("GOOGLE_CLIENT_ID", "Sign-in client ID", hint="From Google Cloud: OAuth client ID, ending .apps.googleusercontent.com.",
            pattern=r"^\S+\.apps\.googleusercontent\.com$", pattern_message="Use the OAuth client ID, ending .apps.googleusercontent.com."),
        Key("GOOGLE_CLIENT_SECRET", "Sign-in client secret", "secret"),
    )),
)  # fmt: skip

KEYS: dict[str, Key] = {k.name: k for g in GROUPS for k in g.keys}


def problem(key: Key, value: str) -> str | None:
    """What's wrong with a value for this key, if anything."""
    if key.kind == "choice" and value not in dict(key.choices):
        return "Choose one of the options."
    if key.kind == "url" and not value.startswith("https://"):
        return "Use a full https:// address."
    if key.pattern and not re.match(key.pattern, value):
        return key.pattern_message
    if len(value) > 500:
        return "That's too long."
    return None
