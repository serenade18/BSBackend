import factory

from apps.merchants.models import Merchant


class MerchantFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Merchant
        django_get_or_create = ["name"]

    brand = "Samsung"
    name = factory.LazyAttribute(lambda m: f"{m.brand} Official Store")
    status = Merchant.Status.APPROVED
    contact_email = factory.LazyAttribute(lambda m: f"{m.brand.lower()}@example.com")
