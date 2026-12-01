from django.contrib import admin, messages
from django.utils.html import format_html

from . import services
from .models import Merchant


@admin.register(Merchant)
class MerchantAdmin(admin.ModelAdmin):
    list_display = ["logo_thumb", "name", "brand", "status", "contact_email", "contact_phone", "staff_count"]
    list_display_links = ["logo_thumb", "name"]
    list_filter = ["status", "brand"]
    search_fields = ["name", "brand", "contact_email", "contact_phone"]
    readonly_fields = ["logo_thumb", "logo_width", "logo_height", "created_at", "updated_at"]
    filter_horizontal = ["staff"]
    actions = ["approve", "pause"]
    fieldsets = [
        (None, {"fields": ["name", "brand", "status"]}),
        ("Logo", {"fields": ["logo", "logo_thumb", "logo_width", "logo_height"]}),
        ("Contact", {"fields": ["contact_email", "contact_phone"]}),
        ("Payouts", {"fields": ["payout_reference"]}),
        ("Team", {"fields": ["staff"]}),
        ("Dates", {"fields": ["created_at", "updated_at"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("staff")

    @admin.display(description="Logo")
    def logo_thumb(self, obj):
        if not obj.logo:
            return "-"
        return format_html('<img src="{}" alt="" style="height:36px;width:auto;border-radius:6px">', obj.logo.url)

    @admin.display(description="Staff")
    def staff_count(self, obj):
        return len(obj.staff.all())

    def _set_status(self, request, queryset, status, verb):
        for merchant in queryset:
            services.set_status(merchant, status)
        self.message_user(request, f"{verb} {queryset.count()} merchant(s).", messages.SUCCESS)

    @admin.action(description="Approve selected merchants (products listed again)")
    def approve(self, request, queryset):
        self._set_status(request, queryset, Merchant.Status.APPROVED, "Approved")

    @admin.action(description="Pause selected merchants (products hidden, no new orders)")
    def pause(self, request, queryset):
        self._set_status(request, queryset, Merchant.Status.PAUSED, "Paused")
