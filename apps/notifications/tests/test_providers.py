import json

import httpx
import pytest
import resend
from resend import exceptions as resend_errors

from apps.notifications import services
from apps.notifications.models import NotificationLog

pytestmark = pytest.mark.django_db
ONFON = "https://api.onfonmedia.test/v1/sms/SendBulkSMS"


@pytest.fixture
def onfon(settings):
    settings.SMS_BACKEND = "onfon"
    settings.ONFON_BASE_URL = "https://api.onfonmedia.test/v1/sms"
    settings.ONFON_API_KEY = "api-key"
    settings.ONFON_CLIENT_ID = "client-id"
    settings.ONFON_SENDER_ID = "BIGSTORE"
    settings.ONFON_ACCESS_KEY = ""


def ok(message_id="fc103131-5931-4530-ba8e-aa223c769536"):
    return {"ErrorCode": 0, "ErrorDescription": "Success",
            "Data": [{"MobileNumber": "254712345678", "MessageId": message_id}]}  # fmt: skip


def send_sms(key="k1", text="Bigstore: Order BS-261201-4795 is on its way."):
    services.sms("254712345678", text, template="order_shipped", key=key)
    return NotificationLog.objects.get(key=key)


def test_onfon_request_and_message_id(onfon, respx_mock):
    route = respx_mock.post(ONFON).respond(200, json=ok())
    log = send_sms()
    assert json.loads(route.calls.last.request.content) == {
        "SenderId": "BIGSTORE", "IsUnicode": False, "IsFlash": False,
        "MessageParameters": [{"Number": "254712345678", "Text": "Bigstore: Order BS-261201-4795 is on its way."}],
        "ApiKey": "api-key", "ClientId": "client-id",
    }  # fmt: skip
    assert "AccessKey" not in route.calls.last.request.headers
    assert (log.status, log.provider_id, log.attempts, log.to) == (
        "sent", "fc103131-5931-4530-ba8e-aa223c769536", 1, "2547****678"
    )  # fmt: skip


def test_onfon_access_key_header_when_set(onfon, settings, respx_mock):
    settings.ONFON_ACCESS_KEY = "access-123"
    route = respx_mock.post(ONFON).respond(200, json=ok())
    send_sms()
    assert route.calls.last.request.headers["AccessKey"] == "access-123"


@pytest.mark.parametrize("code", ["003", "007", "015", "021", "023", 15])
def test_onfon_setup_errors_are_not_retried(onfon, respx_mock, code):
    route = respx_mock.post(ONFON).respond(200, json={"ErrorCode": code, "ErrorDescription": "Invalid SenderId"})
    log = send_sms()
    assert route.call_count == 1
    assert log.status == "failed" and log.attempts == 1
    assert log.error.startswith(f"Onfon error {str(code).zfill(3)}: ")


def test_onfon_temporary_error_is_retried_three_times_then_fails(onfon, respx_mock):
    route = respx_mock.post(ONFON).respond(200, json={"ErrorCode": "006", "ErrorDescription": "Something went wrong"})
    log = send_sms()
    assert route.call_count == 4  # the first try + 3 retries
    assert (log.status, log.attempts) == ("failed", 4)


def test_onfon_down_then_back(onfon, respx_mock):
    route = respx_mock.post(ONFON)
    route.side_effect = [httpx.ConnectError("down"), httpx.Response(503), httpx.Response(200, json=ok("m-2"))]
    log = send_sms()
    assert (log.status, log.attempts, log.provider_id, log.error) == ("sent", 3, "m-2", "")


def test_sms_queued_twice_with_one_key_is_sent_once(onfon, respx_mock):
    route = respx_mock.post(ONFON).respond(200, json=ok())
    send_sms(key="same")
    send_sms(key="same")
    assert route.call_count == 1


def test_a_failed_message_can_be_sent_again(onfon, respx_mock):
    route = respx_mock.post(ONFON)
    route.side_effect = [httpx.Response(200, json={"ErrorCode": "015"}), httpx.Response(200, json=ok())]
    assert send_sms(key="again").status == "failed"
    assert send_sms(key="again").status == "sent"


# ---- Resend ------------------------------------------------------------------------------------


class Calls(list):
    fake = None


@pytest.fixture
def resend_calls(settings, monkeypatch):
    settings.EMAIL_BACKEND_NAME = "resend"
    settings.RESEND_API_KEY = "re_test"
    settings.RESEND_FROM = "Bigstore <orders@bigstore.co.ke>"
    calls = Calls()

    def fake_send(params, options=None):
        calls.append((params, options))
        result = getattr(fake_send, "results", [])
        if result:
            outcome = result.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
        return {"id": f"email-{len(calls)}"}

    monkeypatch.setattr(resend.Emails, "send", fake_send)
    calls.fake = fake_send
    return calls


def reset_email(key="password-reset-1"):
    services.email("jane@example.com", "password_reset", {"name": "Jane", "link": "https://x/reset", "hours": 2},
                   key=key)  # fmt: skip
    return NotificationLog.objects.get(key=key)


def test_resend_params_and_idempotency_key(resend_calls):
    log = reset_email()
    [(params, options)] = resend_calls
    assert params["from"] == "Bigstore <orders@bigstore.co.ke>"
    assert params["to"] == ["jane@example.com"]
    assert params["subject"] == "Reset your Bigstore password"
    assert params["reply_to"] == "support@bigstore.co.ke"
    assert "https://x/reset" in params["html"] and "https://x/reset" in params["text"]
    assert options == {"idempotency_key": "password-reset-1"}
    assert resend.api_key == "re_test"
    assert (log.status, log.provider_id, log.to) == ("sent", "email-1", "j***@example.com")


def test_resend_called_once_per_key_even_after_a_retry(resend_calls):
    resend_calls.fake.results = [resend_errors.RateLimitError("slow down", "rate_limit_exceeded", 429)]
    log = reset_email("k-retry")
    reset_email("k-retry")  # queued again: already sent
    assert len(resend_calls) == 2  # the rate-limited try and its retry
    assert {opts["idempotency_key"] for _, opts in resend_calls} == {"k-retry"}
    assert log.status == "sent" and log.attempts == 2


def test_resend_bad_domain_is_not_retried(resend_calls):
    resend_calls.fake.results = [resend_errors.ValidationError("domain not verified", "validation_error", 403)]
    log = reset_email()
    assert len(resend_calls) == 1
    assert log.status == "failed" and "domain not verified" in log.error
