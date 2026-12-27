from django.contrib import admin, messages

from django.utils import timezone
from datetime import timedelta

from .models import PLAN_FREE, PLAN_MONTHLY, PLAN_MONTHLY_LITE, PLAN_WEEKLY, PLAN_WEEKLY_PLUS, PLANS, Category, BlockedPhone, Order, Product, Store


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "owner", "plan", "plan_expires_at", "weekly_used", "created_at")
    search_fields = ("name", "slug", "owner__email")
    list_filter = ("plan",)
    actions = ["activate_weekly", "activate_weekly_plus", "activate_monthly_lite", "activate_monthly"]
    exclude = ("media_v", "has_logo", "has_cover", "delivery_home", "delivery_office", "free_delivery_over")

    def save_model(self, request, obj, form, change):
        """If the admin picks a paid plan by hand and forgets the end date, set it automatically."""
        if obj.plan != PLAN_FREE and (not obj.plan_expires_at or obj.plan_expires_at <= timezone.now()):
            obj.plan_expires_at = timezone.now() + timedelta(days=PLANS[obj.plan]["days"])
            if obj.plan == PLAN_WEEKLY:
                obj.weekly_used = True
            self.message_user(request, f"تم ضبط تاريخ انتهاء الباقة تلقائياً: {PLANS[obj.plan]['days']} يوماً من الآن.", messages.INFO)
        super().save_model(request, obj, form, change)

    def _activate(self, request, queryset, plan):
        for store in queryset:
            try:
                store.activate(plan)
                self.message_user(request, f"{store.name}: تم التفعيل.", messages.SUCCESS)
            except ValueError as exc:
                self.message_user(request, f"{store.name}: {exc}", messages.ERROR)

    @admin.action(description="تفعيل الباقة الأسبوعية 250 دج (7 أيام، مرة واحدة)")
    def activate_weekly(self, request, queryset):
        self._activate(request, queryset, PLAN_WEEKLY)

    @admin.action(description="تفعيل أو تجديد الأسبوعية المميزة 350 دج (7 أيام)")
    def activate_weekly_plus(self, request, queryset):
        self._activate(request, queryset, PLAN_WEEKLY_PLUS)

    @admin.action(description="تفعيل أو تجديد الشهرية الأساسية 600 دج (30 يوماً)")
    def activate_monthly_lite(self, request, queryset):
        self._activate(request, queryset, PLAN_MONTHLY_LITE)

    @admin.action(description="تفعيل أو تجديد الباقة الشهرية 1250 دج (30 يوماً)")
    def activate_monthly(self, request, queryset):
        self._activate(request, queryset, PLAN_MONTHLY)


admin.site.register(Product)
admin.site.register(Category)
admin.site.register(Order)
admin.site.register(BlockedPhone)
