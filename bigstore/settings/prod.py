from .base import *  # noqa: F403
from .base import env

DEBUG = False
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)  # noqa: F405
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 365)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)  # only once the domain is submitted for preload
CSRF_COOKIE_SECURE = True
AUTH_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True

# Expected on DigitalOcean App Platform: its edge already redirects HTTP to HTTPS (so SECURE_SSL_REDIRECT=false
# there), and HSTS preload stays off until the domain is submitted to the preload list.
SILENCED_SYSTEM_CHECKS = ["security.W021"] + ([] if SECURE_SSL_REDIRECT else ["security.W008"])
