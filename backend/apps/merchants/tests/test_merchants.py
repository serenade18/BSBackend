import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.accounts.tests.factories import UserFactory
from apps.core.tests.images import upload
from apps.merchants import services
from apps.merchants.models import Merchant

from .factories import MerchantFactory

pytestmark = pytest.mark.django_db


def test_name_is_unique():
    MerchantFactory(brand="Samsung")
    with pytest.raises(IntegrityError), transaction.atomic():
        Merchant.objects.create(name="Samsung Official Store", brand="Samsung")


def test_new_merchants_are_approved_by_default():
    assert Merchant.objects.create(name="TCL Official Store", brand="TCL").status == "approved"


def test_approved_queryset_leaves_out_paused_stores():
    samsung = MerchantFactory(brand="Samsung")
    MerchantFactory(brand="Sony", status=Merchant.Status.PAUSED)
    assert list(Merchant.objects.approved()) == [samsung]


def test_clean_normalises_contact_details():
    m = Merchant(
        name=" Apple Official Store ", brand=" Apple ", contact_email="Store@Apple.COM", contact_phone="0712 345 678"
    )
    m.full_clean()
    assert (m.name, m.brand, m.contact_email, m.contact_phone) == (
        "Apple Official Store",
        "Apple",
        "store@apple.com",
        "254712345678",
    )


def test_clean_rejects_a_bad_contact_phone():
    m = Merchant(name="Apple Official Store", brand="Apple", contact_phone="020 123 4567")
    with pytest.raises(ValidationError) as exc:
        m.full_clean()
    assert exc.value.message_dict == {"contact_phone": ["Enter a Kenyan mobile number, like 0712 345 678."]}


def test_contact_details_are_optional():
    Merchant(name="Lenovo Official Store", brand="Lenovo").full_clean()


def test_logo_is_reencoded_and_its_size_stored():
    merchant = MerchantFactory(brand="TCL", logo=upload("tcl.webp", "PNG", size=(300, 120)))
    merchant.refresh_from_db()
    assert merchant.logo.name.startswith("merchants/logos/tcl")
    assert merchant.logo.name.endswith(".png")  # named after the real format
    assert (merchant.logo_width, merchant.logo_height) == (300, 120)


def test_logo_validation_rejects_other_files():
    m = Merchant(name="Sony Official Store", brand="Sony", logo=upload("sony.gif", "GIF", mode="RGB"))
    with pytest.raises(ValidationError) as exc:
        m.full_clean()
    assert exc.value.message_dict == {"logo": ["Upload a PNG, JPG or WebP image."]}


def test_saving_again_does_not_reencode_the_stored_logo():
    merchant = MerchantFactory(brand="TCL", logo=upload("tcl.png"))
    first = merchant.logo.name
    merchant.brand = "TCL"
    merchant.save()
    assert merchant.logo.name == first


def test_staff_can_be_linked_to_stores():
    user = UserFactory()
    samsung = MerchantFactory(brand="Samsung")
    samsung.staff.add(user)
    assert list(user.merchant_stores.all()) == [samsung]


def test_set_status_pauses_and_approves():
    merchant = MerchantFactory(brand="Sony")
    services.set_status(merchant, Merchant.Status.PAUSED)
    merchant.refresh_from_db()
    assert merchant.is_approved is False
    services.set_status(merchant, "approved")
    merchant.refresh_from_db()
    assert merchant.is_approved is True


def test_set_status_rejects_unknown_values():
    with pytest.raises(ValueError):
        services.set_status(MerchantFactory(), "closed")
