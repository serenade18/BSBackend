import re

import pytest
from django.template.loader import render_to_string

from apps.notifications.models import NotificationLog

pytestmark = pytest.mark.django_db
TEMPLATES = ["order_receipt", "merchant_order", "order_cancelled", "password_reset"]


@pytest.mark.parametrize("name", TEMPLATES)
def test_each_template_renders_subject_html_and_text(name, two_store_order):
    from apps.notifications.services import _summary

    order = two_store_order
    items = list(order.items.all())
    context = {**_summary(order), "merchant": items[0].merchant, "items_total": 120000, "units": 1, "name": "Jane",
               "link": "https://bigstore.co.ke/reset-password?uid=u&token=t", "hours": 2,
               "support_email": "support@bigstore.co.ke", "frontend_url": "https://bigstore.co.ke"}  # fmt: skip
    subject = render_to_string(f"emails/{name}.subject.txt", context).strip()
    html = render_to_string(f"emails/{name}.html", context)
    text = render_to_string(f"emails/{name}.txt", context)
    assert subject and "\n" not in subject
    assert html.startswith("<!doctype html>") and "#101C35" in html and "logo-white.png" in html
    assert "{{" not in html + text and "{%" not in html + text
    assert not re.search(r"<[a-z]", text)  # the plain text part has no HTML
    if name != "password_reset":
        assert order.number in subject and order.number in text


def test_password_reset_request_emails_the_link(api, user, outbox):
    res = api.post("/api/auth/password-reset/", {"email": "JANE@example.com"}, format="json")
    assert res.status_code == 204
    [mail] = outbox.emails_to("jane@example.com")
    assert mail["subject"] == "Reset your Bigstore password"
    link = re.search(r"https://bigstore\.co\.ke/reset-password\?uid=[\w-]+&token=[\w-]+", mail["text"]).group(0)
    assert link.replace("&", "&amp;") in mail["html"]
    assert "works for 2 hours" in mail["text"]
    assert mail["key"].startswith(f"password-reset-{user.public_id}-")
    assert NotificationLog.objects.get(template="password_reset").order is None


def test_password_reset_for_unknown_email_sends_nothing(api, db, outbox):
    assert api.post("/api/auth/password-reset/", {"email": "nobody@example.com"}, format="json").status_code == 204
    assert outbox.emails == [] and not NotificationLog.objects.exists()
