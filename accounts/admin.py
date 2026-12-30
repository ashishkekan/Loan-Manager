from django.contrib import admin

from accounts.models import (
    Branch,
    BranchTarget,
    Company,
    EmployeeIncentive,
    KYCDocument,
    Profile,
)


@admin.register(EmployeeIncentive)
class EmployeeIncentiveAdmin(admin.ModelAdmin):
    list_display = (
        "employee",
        "branch",
        "period_start",
        "period_end",
        "incentive_amount",
        "status",
        "paid_date",
    )
    list_filter = ("status", "branch")
    search_fields = ("employee__username", "employee__email")


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "active", "created_at")
    list_filter = ("active",)
    search_fields = ("code", "name")


@admin.register(BranchTarget)
class BranchTargetAdmin(admin.ModelAdmin):
    list_display = (
        "branch",
        "period_start",
        "period_end",
        "disbursement_target",
        "collection_target",
        "recovery_target",
    )
    list_filter = ("branch", "period_start")


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "active", "created_at")
    list_filter = ("active",)
    search_fields = ("code", "name")


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "role",
        "branch",
        "kyc_verified",
        "credit_score",
        "available_funds",
    )
    list_filter = ("role", "kyc_verified")
    search_fields = ("user__username", "user__email", "pan_number")


@admin.register(KYCDocument)
class KYCDocumentAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "doc_type",
        "status",
        "expiry_date",
        "verified_by",
        "created_at",
    )
    list_filter = ("doc_type", "status")
    search_fields = ("user__username", "document_number", "title")
    readonly_fields = ("verified_by", "verified_at", "created_at")


# Register your models here.
