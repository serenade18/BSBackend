import factory

from apps.catalog.models import Category, CategoryGroup, Product, ProductColour, ProductVariant
from apps.core.tests.images import upload
from apps.merchants.tests.factories import MerchantFactory


class CategoryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Category
        django_get_or_create = ["slug"]

    slug = "smartphones"
    name = "Smartphones"
    title = "Smartphones & Mobile Phones"
    description = "Approved brands and models."
    banner = factory.LazyFunction(lambda: upload("banner.png", size=(274, 88)))
    banner_alt = "Category: Smartphones"
    all_label = "All phones"
    option_label = "Storage"


class GroupFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CategoryGroup

    category = factory.SubFactory(CategoryFactory)
    key = "new"
    label = "New generation"


class ProductFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Product

    name = "Samsung Galaxy S25 Ultra"
    brand = "Samsung"
    category = factory.SubFactory(CategoryFactory)
    merchant = factory.SubFactory(MerchantFactory, brand="Samsung")
    status = Product.Status.ACTIVE


class VariantFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = ProductVariant

    product = factory.SubFactory(ProductFactory)
    slug = factory.Sequence(lambda n: f"variant-{n}")
    sku = factory.LazyAttribute(lambda v: v.slug.upper())
    name = factory.LazyAttribute(lambda v: f"{v.product.name} {v.storage}".strip())
    storage = "256GB"
    spec = "256GB · 12GB RAM"
    price = 120000
    stock = 10
    image = factory.LazyFunction(lambda: upload("phone.png", size=(47, 47)))
    image_alt = factory.LazyAttribute(lambda v: v.product.name)
    sort_order = factory.Sequence(lambda n: n)


class ColourFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = ProductColour

    product = factory.SubFactory(ProductFactory)
    name = "Titanium Black"
    hex = "#2B2D31"
