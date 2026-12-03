import factory

from apps.accounts.models import Address, User

PASSWORD = "Sunrise2026"


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    first_name = "Jane"
    last_name = "Wanjiku"
    email = factory.Sequence(lambda n: f"buyer{n}@example.com")
    phone = factory.Sequence(lambda n: f"2547{n:08d}")
    password = factory.PostGenerationMethodCall("set_password", PASSWORD)

    @factory.post_generation
    def _save(obj, create, extracted, **kwargs):
        if create:
            obj.save()


class AdminFactory(UserFactory):
    email = factory.Sequence(lambda n: f"staff{n}@bigstore.co.ke")
    phone = factory.Sequence(lambda n: f"2541{n:08d}")
    is_staff = True
    staff_role = "admin"


class AddressFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Address

    user = factory.SubFactory(UserFactory)
    label = "Home"
    name = "Jane Wanjiku"
    phone = "254712345678"
    county = "Nairobi"
    town = "Kilimani"
    address = "Argwings Kodhek Rd, Apt 5B"
