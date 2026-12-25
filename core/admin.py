from django.contrib import admin, messages

from .models import PLAN_MONTHLY, PLAN_WEEKLY, BlockedPhone, Order, Product, Store


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "owner", "plan", "plan_expires_at", "weekly_used", "created_at")
    search_fields = ("name", "slug", "owner__email")
    list_filter = ("plan",)
    actions = ["activate_weekly", "activate_monthly"]

    def _activate(self, request, queryset, plan):
        for store in queryset:
            try:
                store.activate(plan)
                self.message_user(request, f"{store.name}: تم التفعيل.", messages.SUCCESS)
            except ValueError as exc:
                self.message_user(request, f"{store.name}: {exc}", messages.ERROR)

    @admin.action(description="تفعيل الباقة الأسبوعية (7 أيام، مرة واحدة)")
    def activate_weekly(self, request, queryset):
        self._activate(request, queryset, PLAN_WEEKLY)

    @admin.action(description="تفعيل أو تجديد الباقة الشهرية (30 يوماً)")
    def activate_monthly(self, request, queryset):
        self._activate(request, queryset, PLAN_MONTHLY)


admin.site.register(Product)
admin.site.register(Order)
admin.site.register(BlockedPhone)
