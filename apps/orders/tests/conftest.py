import pytest

from apps.accounts.tests.conftest import admin_api, signed_in, staff, user  # noqa: F401  (shared fixtures)
from apps.catalog.models import Product
from apps.catalog.tests.factories import ColourFactory, ProductFactory, VariantFactory
from apps.merchants.tests.factories import MerchantFactory


@pytest.fixture
def shop(db):
    samsung, tcl = MerchantFactory(brand="Samsung"), MerchantFactory(brand="TCL")
    s25_product = ProductFactory(merchant=samsung)
    ColourFactory(product=s25_product, name="Titanium Black")
    return {
        "s25": VariantFactory(product=s25_product, slug="galaxy-s25-ultra-256", name="Samsung Galaxy S25 Ultra 256GB",
                              price=120000, compare_at_price=130000, stock=10),
        "tab": VariantFactory(product=ProductFactory(name="Samsung Galaxy Tab S10 Ultra", merchant=samsung),
                              slug="galaxy-tab-s10-ultra", name="Samsung Galaxy Tab S10 Ultra", storage="256GB",
                              price=143000, stock=1),
        "tv": VariantFactory(product=ProductFactory(name='TCL 75C645 75" 4K QLED', brand="TCL", merchant=tcl),
                             slug="tcl-75c645", name='TCL 75C645 75" 4K QLED', storage="", price=196800, stock=5),
        "fold8": VariantFactory(product=ProductFactory(name="Fold8", status=Product.Status.COMING_SOON, merchant=samsung),
                                slug="galaxy-z-fold8", name="Samsung Galaxy Z Fold8", price=0, stock=0),
    }  # fmt: skip


def checkout(*items, method="delivery", county="Nairobi", payment="mpesa", **extra):
    body = {
        "items": [{"productId": v.id, "qty": q, "variant": label} for v, q, label in items],
        "contact": {"name": "Jane Wanjiku", "email": "Jane@Example.com", "phone": "0712 345 678"},
        "delivery": {"method": method, "county": county, "town": "Kilimani", "address": "Argwings Kodhek Rd, Apt 5B",
                     "notes": ""},
        "payment": {"method": payment, "phone": "0712 345 678"},
        "saveAddress": False,
    }  # fmt: skip
    body.update(extra)
    return body
