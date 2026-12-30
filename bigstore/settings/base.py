"""Settings shared by every environment. Secrets and per-environment values come from env vars."""

from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost"])

API_BASE_URL = env("API_BASE_URL", default="http://localhost:8000")
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:3000")
FRONTEND_ORIGINS = env.list("FRONTEND_ORIGINS", default=["http://localhost:3000"])
# The store's Node server (frontend/dist). Set, Django serves the store on its own address by passing it every
# path that isn't /api/ or /media/ (apps/core/storefront.py). Empty where a proxy in front routes them.
STOREFRONT_URL = env("STOREFRONT_URL", default="")
# Where Django reaches the store to drop its cache when staff save something (apps/core/store_cache.py), and the
# secret both sides share. On the server: STOREFRONT_INTERNAL_URL=http://127.0.0.1:3000. Either empty: off.
STOREFRONT_INTERNAL_URL = env("STOREFRONT_INTERNAL_URL", default=STOREFRONT_URL)
REVALIDATE_SECRET = env("REVALIDATE_SECRET", default="")
# content migration 0006 fills an empty database with the store (fixtures/); the tests turn it off
SEED_STORE_ON_MIGRATE = env.bool("SEED_STORE_ON_MIGRATE", default=True)
# Bigstore is a single seller: buyers and staff only ever see "Bigstore", and /admin has no Merchants, commission or
# payouts. The stores on record stay as they are; true brings their names and those screens back.
MARKETPLACE = env.bool("MARKETPLACE", default=False)

# No Django admin: the back office is the Next.js /admin, backed by /api/admin/ endpoints.
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "django.contrib.humanize",  # intcomma in the email templates
    # third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
    # ours
    "apps.core",
    "apps.accounts",
    "apps.merchants",
    "apps.catalog",
    "apps.delivery",
    "apps.cart",
    "apps.promotions",
    "apps.orders",
    "apps.payments",
    "apps.notifications",
    "apps.alerts",
    "apps.reviews",
    "apps.adminapi",
    "apps.content",
    "apps.media",
    "apps.integrations",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "bigstore.urls"
WSGI_APPLICATION = "bigstore.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
            ],
        },
    },
]

DATABASES = {"default": env.db("DATABASE_URL", default="postgres://bigstore:bigstore@localhost:5432/bigstore")}
DATABASES["default"]["ATOMIC_REQUESTS"] = False
# Keep a connection for a minute: opening one per request is slow when the database is on another server
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=0)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Redis for the cache (catalogue responses, throttles) and later the Celery queue. Optional for small
# deployments (e.g. staging on App Platform): without it each process keeps its own in-memory cache.
REDIS_URL = env("REDIS_URL", default="")
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
    if REDIS_URL
    else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "apps.accounts.validators.LetterAndNumberValidator"},
    {"NAME": "apps.accounts.validators.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Uploads: an S3-compatible bucket when configured, else MEDIA_ROOT (development)
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME", default="")
AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL", default="") or None
AWS_S3_CUSTOM_DOMAIN = (
    env("CDN_BASE_URL", default="").removeprefix("https://").removeprefix("http://").rstrip("/") or None
)
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME", default="") or None  # e.g. fra1 for DigitalOcean Spaces
AWS_DEFAULT_ACL = env("AWS_DEFAULT_ACL", default="") or None  # "public-read" on Spaces (files are private by default)
AWS_LOCATION = env("AWS_LOCATION", default="")  # folder in the bucket, e.g. "staging", to share one bucket
# "virtual": image URLs like https://<bucket>.<region>.digitaloceanspaces.com/…
AWS_S3_ADDRESSING_STYLE = env("AWS_S3_ADDRESSING_STYLE", default="") or None
AWS_QUERYSTRING_AUTH = False  # public product images; nothing private is uploaded
AWS_S3_FILE_OVERWRITE = False
AWS_S3_OBJECT_PARAMETERS = {"CacheControl": "public, max-age=31536000, immutable"}  # every upload has its own name
STORAGES = {
    "default": {
        "BACKEND": "storages.backends.s3.S3Storage"
        if AWS_STORAGE_BUCKET_NAME
        else "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# ---- API ----------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.CookieJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_RENDERER_CLASSES": ["djangorestframework_camel_case.render.CamelCaseJSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "djangorestframework_camel_case.parser.CamelCaseJSONParser",
        "djangorestframework_camel_case.parser.CamelCaseFormParser",
        "djangorestframework_camel_case.parser.CamelCaseMultiPartParser",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {
        "login_ip": env("THROTTLE_LOGIN", default="5/min"),
        "login_identifier": env("THROTTLE_LOGIN", default="5/min"),
        "register": env("THROTTLE_REGISTER", default="10/hour"),
        "password_reset": env("THROTTLE_PASSWORD_RESET", default="5/hour"),
        "admin_signup": env("THROTTLE_ADMIN_SIGNUP", default="5/hour"),
        "staff_invite": env("THROTTLE_STAFF_INVITE", default="30/hour"),
        "place_order": env("THROTTLE_PLACE_ORDER", default="20/hour"),
        "coupon_check": env("THROTTLE_COUPON_CHECK", default="40/min"),
        "product_alert": env("THROTTLE_PRODUCT_ALERT", default="20/hour"),
        "review": env("THROTTLE_REVIEW", default="30/hour"),
        "order_lookup": env("THROTTLE_ORDER_LOOKUP", default="30/min"),
    },
    "EXCEPTION_HANDLER": "apps.core.exceptions.exception_handler",
    "NUM_PROXIES": env.int("NUM_PROXIES", default=0),  # 1 behind a load balancer, so throttles see the real IP
    "JSON_UNDERSCOREIZE": {"no_underscore_before_number": True},
}

# camelCase keys in and out. Objects keyed by order status ({"awaiting_payment": 3, …}) keep their keys,
# since the keys are enum values.
JSON_CAMEL_CASE = {
    "JSON_UNDERSCOREIZE": {
        "no_underscore_before_number": False,
        "ignore_fields": ("status_counts", "statusCounts", "counts"),
        "ignore_keys": None,
    }
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Bigstore Kenya API",
    "DESCRIPTION": "Marketplace API for bigstore.co.ke. JSON keys are camelCase.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "CAMELIZE_NAMES": False,
    "ENUM_NAME_OVERRIDES": {
        "DeliveryMethodEnum": ["delivery", "pickup"],
        "PaymentMethodEnum": ["mpesa", "card"],
        "OrderStatusEnum": "apps.orders.models.OrderStatus",
        "PromoVariantEnum": "apps.content.models.PromoBanner.Variant",
        "TileVariantEnum": "apps.content.models.CategoryTile.Variant",
        "TileSizeEnum": "apps.content.models.CategoryTile.Size",
        "StaffRoleEnum": "apps.accounts.models.StaffRole",
        "HomePositionEnum": "apps.content.models.PromoBanner.HomePosition",
        "PayoutMethodEnum": "apps.merchants.models.Payout.Method",
    },
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.contrib.djangorestframework_camel_case.camelize_serializer_fields",
        "drf_spectacular.hooks.postprocess_schema_enums",
    ],
}

# ---- Auth cookies (JWT) --------------------------------------------------------------

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,  # the login service does it
    "USER_ID_FIELD": "public_id",  # the integer pk never leaves the server
    "USER_ID_CLAIM": "sub",
    "SIGNING_KEY": SECRET_KEY,
}

COOKIE_DOMAIN = env("COOKIE_DOMAIN", default="") or None
AUTH_COOKIE_SECURE = env.bool("AUTH_COOKIE_SECURE", default=True)
# Buyers and admins are separate accounts with separate sessions (cookie names and paths), so one
# browser can be signed in to the store and to /admin at once, and neither session works for the other.
AUTH_COOKIES = {
    "buyer": {"access": "access", "refresh": "refresh", "access_path": "/", "refresh_path": "/api/auth/"},
    "admin": {
        "access": "admin_access",
        "refresh": "admin_refresh",
        "access_path": "/api/admin/",
        "refresh_path": "/api/admin/auth/",
    },
}
ADMIN_SIGNUP_CODE = env("ADMIN_SIGNUP_CODE", default="")  # empty: admin sign-up is turned off
AUTH_REMEMBER_DAYS = 30

CSRF_COOKIE_NAME = "csrftoken"
CSRF_COOKIE_HTTPONLY = False  # the frontend reads it and echoes it in X-CSRFToken
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = AUTH_COOKIE_SECURE
CSRF_COOKIE_DOMAIN = COOKIE_DOMAIN
CSRF_TRUSTED_ORIGINS = FRONTEND_ORIGINS

CORS_ALLOWED_ORIGINS = FRONTEND_ORIGINS
CORS_ALLOW_CREDENTIALS = True

# Password reset links (also used by the notifications app later)
PASSWORD_RESET_TIMEOUT = 60 * 60 * 2  # 2 hours

# ---- Celery --------------------------------------------------------------------------

CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_RESULT_BACKEND = None
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ACKS_LATE = True
# No Redis (e.g. staging): there's no broker or worker, so tasks (SMS, email) run in the web process
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=not REDIS_URL)
CELERY_BEAT_SCHEDULE = {
    "payments-sasapay-sweep": {"task": "apps.payments.tasks.sweep_sasapay_task", "schedule": 60.0},
    "payments-paystack-sweep": {"task": "apps.payments.tasks.sweep_paystack_task", "schedule": 300.0},
    "product-alerts": {"task": "apps.alerts.tasks.send_due_task", "schedule": 300.0},
    "review-requests": {"task": "apps.reviews.tasks.ask_due_task", "schedule": 3600.0},
}

# ---- Payments --------------------------------------------------------------------------------

PAYMENTS_BACKEND = env("PAYMENTS_BACKEND", default="fake")  # fake | live
SASAPAY_BASE_URL = env("SASAPAY_BASE_URL", default="https://sandbox.sasapay.app/api")
SASAPAY_CLIENT_ID = env("SASAPAY_CLIENT_ID", default="")
SASAPAY_CLIENT_SECRET = env("SASAPAY_CLIENT_SECRET", default="")
SASAPAY_MERCHANT_CODE = env("SASAPAY_MERCHANT_CODE", default="")
SASAPAY_MPESA_NETWORK_CODE = env("SASAPAY_MPESA_NETWORK_CODE", default="63902")
SASAPAY_CALLBACK_TOKEN = env("SASAPAY_CALLBACK_TOKEN", default="")
PAYSTACK_SECRET_KEY = env("PAYSTACK_SECRET_KEY", default="")

# ---- Notifications ---------------------------------------------------------------------------

SMS_BACKEND = env("SMS_BACKEND", default="console")  # console | onfon
ONFON_BASE_URL = env("ONFON_BASE_URL", default="https://api.onfonmedia.co.ke/v1/sms")
ONFON_API_KEY = env("ONFON_API_KEY", default="")
ONFON_CLIENT_ID = env("ONFON_CLIENT_ID", default="")
ONFON_SENDER_ID = env("ONFON_SENDER_ID", default="")
ONFON_ACCESS_KEY = env("ONFON_ACCESS_KEY", default="")  # only if the Onfon account needs the AccessKey header
EMAIL_BACKEND_NAME = env("EMAIL_BACKEND_NAME", default="console")  # console | resend
RESEND_API_KEY = env("RESEND_API_KEY", default="")
RESEND_FROM = env("RESEND_FROM", default="Bigstore <orders@bigstore.co.ke>")

# ---- Google ------------------------------------------------------------------------------------
# These and the keys above can also be set in /admin (Settings & configuration), which wins over .env

GOOGLE_ANALYTICS_ID = env("GOOGLE_ANALYTICS_ID", default="")
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")
CONFIG_ENCRYPTION_KEY = env("CONFIG_ENCRYPTION_KEY", default="")  # encrypts keys saved in /admin; else SECRET_KEY
SUPPORT_EMAIL = env("SUPPORT_EMAIL", default="support@bigstore.co.ke")

# ---- Logging -------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
