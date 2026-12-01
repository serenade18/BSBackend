from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import AdminUserCreationForm, UserChangeForm

from .models import Address, User


class UserCreateForm(AdminUserCreationForm):
    class Meta:
        model = User
        fields = ("email", "phone", "first_name", "last_name")


class UserEditForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


class AddressInline(admin.TabularInline):
    model = Address
    extra = 0
    fields = ["label", "name", "phone", "county", "town", "address", "notes", "is_default"]


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ["label", "user", "name", "county", "town", "is_default", "created_at"]
    list_filter = ["county", "is_default"]
    search_fields = ["public_id", "user__email", "name", "phone", "town", "address"]
    raw_id_fields = ["user"]
    readonly_fields = ["public_id", "created_at", "updated_at"]


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [AddressInline]
    add_form = UserCreateForm
    form = UserEditForm
    ordering = ["-date_joined"]
    list_display = ["email", "first_name", "last_name", "phone", "is_staff", "is_active", "date_joined"]
    list_filter = ["is_staff", "is_active", "marketing_opt_in"]
    search_fields = ["email", "first_name", "last_name", "phone", "public_id"]
    readonly_fields = ["public_id", "date_joined", "last_login", "created_at", "updated_at"]
    fieldsets = [
        (None, {"fields": ["public_id", "email", "password"]}),
        ("Personal", {"fields": ["first_name", "last_name", "phone", "marketing_opt_in"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"]}),
        ("Dates", {"fields": ["date_joined", "last_login", "created_at", "updated_at"]}),
    ]
    add_fieldsets = [
        (
            None,
            {
                "classes": ["wide"],
                "fields": ["email", "phone", "first_name", "last_name", "usable_password", "password1", "password2"],
            },
        ),
    ]
