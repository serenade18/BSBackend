import hashlib

from rest_framework.throttling import SimpleRateThrottle

from apps.core.phone import normalize_phone


class _IPThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginIPThrottle(_IPThrottle):
    scope = "login_ip"


class RegisterThrottle(_IPThrottle):
    scope = "register"


class PasswordResetThrottle(_IPThrottle):
    scope = "password_reset"


class AdminSignupThrottle(_IPThrottle):
    """Guards the shared admin code against guessing."""

    scope = "admin_signup"


class LoginIdentifierThrottle(SimpleRateThrottle):
    """Per account being tried, whatever IP the attempts come from. '0712…' and '+254 712…' count as one."""

    scope = "login_identifier"

    def get_cache_key(self, request, view):
        raw = request.data.get("identifier") if hasattr(request.data, "get") else None
        if not isinstance(raw, str) or not raw.strip():
            return None
        ident = normalize_phone(raw) or raw.strip().lower()
        digest = hashlib.sha256(ident.encode()).hexdigest()  # no emails or numbers in cache keys
        return self.cache_format % {"scope": self.scope, "ident": digest}


class StaffInviteThrottle(_IPThrottle):
    """Guards invitation links against guessing (opening the link and accepting it)."""

    scope = "staff_invite"
