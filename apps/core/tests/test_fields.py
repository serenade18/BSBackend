import pytest
from django.core.exceptions import ValidationError

from apps.core.fields import PhoneFormField
from apps.merchants.models import Merchant


@pytest.mark.parametrize("raw", ["0712 345 678", "+254 712 345 678", "(0712) 345-678", "712345678", "254712345678"])
def test_phone_form_field_accepts_any_frontend_format(raw):
    assert PhoneFormField().clean(raw) == "254712345678"


def test_phone_form_field_keeps_bad_input_for_the_model_to_reject():
    assert PhoneFormField().clean("020 123 4567") == "020 123 4567"


@pytest.mark.django_db
def test_phone_model_field_normalises_and_validates():
    m = Merchant(name="Apple Official Store", brand="Apple", contact_phone="+254 712 345 678")
    m.full_clean()
    assert m.contact_phone == "254712345678"

    m.contact_phone = "020 123 4567"
    with pytest.raises(ValidationError) as exc:
        m.full_clean()
    assert exc.value.message_dict == {"contact_phone": ["Enter a Kenyan mobile number, like 0712 345 678."]}
