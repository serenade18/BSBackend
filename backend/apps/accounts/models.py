import shortuuid
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.kenya import COUNTY_CHOICES
from apps.core.models import TimeStamped
from apps.core.phone import normalize_phone


def new_user_id() -> str:
    return f"u_{shortuuid.ShortUUID().random(length=10)}"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, phone, password, **extra):
        if not email:
            raise ValueError("Users need an email address.")
        normalized = normalize_phone(phone)
        if not normalized:
            raise ValueError("Users need a valid Kenyan mobile number.")
        user = self.model(email=self.normalize_email(email).lower(), phone=normalized, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, phone, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, phone, password, **extra)

    def create_superuser(self, email, phone, password=None, **extra):
        extra["is_staff"] = True
        extra["is_superuser"] = True
        return self._create_user(email, phone, password, **extra)


class User(AbstractBaseUser, PermissionsMixin, TimeStamped):
    public_id = models.CharField(max_length=16, unique=True, default=new_user_id, editable=False)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=12, unique=True, help_text="2547XXXXXXXX")
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(default=timezone.now)
    marketing_opt_in = models.BooleanField(default=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["phone", "first_name", "last_name"]

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self):
        return f"{self.get_full_name()} <{self.email}>"

    def clean(self):
        super().clean()
        self.email = self.email.strip().lower()
        normalized = normalize_phone(self.phone)
        if not normalized:
            raise ValidationError({"phone": "Enter a Kenyan mobile number, like 0712 345 678."})
        self.phone = normalized

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self):
        return self.first_name


def new_address_id() -> str:
    return f"a_{shortuuid.ShortUUID().random(length=10)}"


class Address(TimeStamped):
    """A saved delivery address. Each buyer has at most one default (enforced by a constraint)."""

    public_id = models.CharField(max_length=16, unique=True, default=new_address_id, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField(max_length=40, help_text='"Home", "Office" or the buyer\'s own name for it')
    name = models.CharField(max_length=120, help_text="Who receives deliveries here")
    phone = models.CharField(max_length=12, help_text="2547XXXXXXXX")
    county = models.CharField(max_length=40, choices=COUNTY_CHOICES)
    town = models.CharField(max_length=80)
    address = models.CharField(max_length=200)
    notes = models.CharField(max_length=300, blank=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_default", "created_at", "id"]
        verbose_name_plural = "addresses"
        constraints = [
            models.UniqueConstraint(
                fields=["user"], condition=models.Q(is_default=True), name="one_default_address_per_user"
            ),
        ]

    def __str__(self):
        return f"{self.label}: {self.address}, {self.town}"
