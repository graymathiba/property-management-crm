from django.contrib import admin

from apps.leasing.models import Invoice, Lease, Payment


class InvoiceInline(admin.TabularInline):
    model = Invoice
    extra = 0
    fields = ("amount", "due_date", "status", "description")
    show_change_link = True


@admin.register(Lease)
class LeaseAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "unit", "start_date", "end_date", "rent_amount", "status")
    list_filter = ("status",)
    search_fields = ("tenant__user__email", "unit__unit_number", "unit__property__name")
    raw_id_fields = ("tenant", "unit")
    date_hierarchy = "start_date"
    inlines = [InvoiceInline]


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    fields = ("amount", "method", "status", "reference", "payment_date")


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "lease", "amount", "due_date", "status")
    list_filter = ("status",)
    search_fields = ("tenant__user__email", "description")
    raw_id_fields = ("tenant", "lease")
    date_hierarchy = "due_date"
    inlines = [PaymentInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("id", "invoice", "amount", "method", "gateway", "status", "payment_date")
    list_filter = ("status", "method", "gateway")
    search_fields = ("reference", "invoice__tenant__user__email")
    raw_id_fields = ("invoice",)