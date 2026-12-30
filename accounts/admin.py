from django.contrib import admin

from accounts.models import KYCDocument, Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "kyc_verified", "credit_score", "available_funds")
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
