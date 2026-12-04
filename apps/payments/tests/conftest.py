import pytest

from apps.accounts.tests.conftest import admin_api, signed_in, staff, user  # noqa: F401  (shared fixtures)
from apps.orders.tests.conftest import shop  # noqa: F401


@pytest.fixture(autouse=True)
def _payment_settings(settings):
    settings.SASAPAY_CALLBACK_TOKEN = "cb-token-0123456789abcdef"
    settings.SASAPAY_BASE_URL = "https://sandbox.sasapay.test/api"
    settings.SASAPAY_CLIENT_ID = "client"
    settings.SASAPAY_CLIENT_SECRET = "secret"
    settings.SASAPAY_MERCHANT_CODE = "600980"
    settings.PAYSTACK_SECRET_KEY = "sk_test_abc"
    settings.API_BASE_URL = "https://api.bigstore.test"
    settings.FRONTEND_URL = "https://bigstore.test"


@pytest.fixture
def live(settings):
    settings.PAYMENTS_BACKEND = "live"
