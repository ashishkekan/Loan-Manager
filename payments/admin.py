from django.contrib import admin
from payments.models import PaymentAllocationRule


@admin.register(PaymentAllocationRule)
class PaymentAllocationRuleAdmin(admin.ModelAdmin):
    list_display = ("loan", "priority", "component", "active")
    list_filter = ("component", "active")
