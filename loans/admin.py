import csv

from django.contrib import admin
from django.http import HttpResponse

from loans.models import (
    Investment,
    Loan,
    LoanDisbursement,
    LoanDocument,
    LoanNote,
    SupportMessage,
    SupportTicket,
    ApprovalHistory,
    CollectionActivity,
    CollectionCase,
    LateFeeRule,
    LoanApproval,
    SettlementQuote,
    InvestorPayout,
    ApprovalChecklistItem,
    RateRevision,
    LoanTopUpRequest,
    RefinanceRequest,
    LegalCase,
    FieldVisit,
    RepossessionCase,
    SettlementApproval,
    PushSubscription,
    OfflineCollectionEntry,
    LedgerAccount,
    JournalEntry,
    JournalLine,
    BankTransaction,
    TaxEntry,
    LoanApplication,
    ApplicationParty,
    ApplicationChecklistItem,
    CreditAppraisal,
    SanctionVersion,
    DisbursementChecklistItem,
    DisbursementTranche,
    SettlementPolicy,
    WriteOffRecovery,
    CollectionStrategy,
)


@admin.register(
    LoanTopUpRequest,
    RefinanceRequest,
    LegalCase,
    FieldVisit,
    RepossessionCase,
    SettlementApproval,
    PushSubscription,
    OfflineCollectionEntry,
)
class NextFeatureAdmin(admin.ModelAdmin):
    list_display = ("id", "created_at")
    readonly_fields = ("created_at",)


@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ("company", "code", "name", "account_type", "active")
    list_filter = ("account_type", "active", "company")
    search_fields = ("code", "name")


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = (
        "company",
        "entry_date",
        "reference",
        "description",
        "status",
        "created_by",
    )
    list_filter = ("status", "company", "entry_date")
    search_fields = ("reference", "description")


@admin.register(JournalLine)
class JournalLineAdmin(admin.ModelAdmin):
    list_display = ("entry", "account", "debit", "credit")
    list_filter = ("account",)


@admin.register(BankTransaction)
class BankTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "company",
        "transaction_date",
        "reference",
        "amount",
        "direction",
        "status",
    )
    list_filter = ("status", "direction", "company")
    search_fields = ("reference", "description")


@admin.register(TaxEntry)
class TaxEntryAdmin(admin.ModelAdmin):
    list_display = (
        "company",
        "tax_type",
        "tax_date",
        "taxable_amount",
        "tax_amount",
        "status",
    )
    list_filter = ("tax_type", "status", "company")


@admin.register(LoanApplication)
class LoanApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "applicant",
        "loan_type",
        "requested_amount",
        "status",
        "source",
        "created_at",
    )
    list_filter = ("status", "loan_type", "source")
    search_fields = ("loan_name", "applicant__username", "applicant__email")


@admin.register(ApplicationParty)
class ApplicationPartyAdmin(admin.ModelAdmin):
    list_display = ("application", "party_type", "name", "kyc_status")
    list_filter = ("party_type", "kyc_status")


@admin.register(
    ApplicationChecklistItem,
    CreditAppraisal,
    SanctionVersion,
    DisbursementChecklistItem,
    DisbursementTranche,
)
class OriginationAdmin(admin.ModelAdmin):
    list_display = ("id",)


@admin.register(SettlementPolicy)
class SettlementPolicyAdmin(admin.ModelAdmin):
    list_display = ("max_discount_percent", "requires_approval_above_percent", "active")


@admin.register(WriteOffRecovery)
class WriteOffRecoveryAdmin(admin.ModelAdmin):
    list_display = ("write_off", "recovery_date", "amount", "created_by")
    list_filter = ("recovery_date",)


@admin.register(CollectionStrategy)
class CollectionStrategyAdmin(admin.ModelAdmin):
    list_display = ("risk_grade", "dpd_bucket", "action", "escalation_level", "active")
    list_filter = ("risk_grade", "dpd_bucket", "active")


@admin.register(LoanApproval)
class LoanApprovalAdmin(admin.ModelAdmin):
    list_display = ("loan", "status", "assigned_to", "current_level", "updated_at")
    list_filter = ("status", "current_level")
    search_fields = ("loan__loan_name", "loan__user__username")


@admin.register(ApprovalHistory)
class ApprovalHistoryAdmin(admin.ModelAdmin):
    list_display = ("approval", "from_status", "to_status", "actor", "created_at")
    list_filter = ("to_status",)


@admin.register(LateFeeRule)
class LateFeeRuleAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "grace_days",
        "fee_type",
        "fee_value",
        "penal_interest_rate",
        "active",
    )
    list_filter = ("active", "fee_type")


@admin.register(CollectionCase)
class CollectionCaseAdmin(admin.ModelAdmin):
    list_display = (
        "loan",
        "status",
        "dpd_bucket",
        "escalation_level",
        "assigned_to",
        "outstanding_amount",
    )
    list_filter = ("status", "dpd_bucket", "escalation_level")
    search_fields = ("loan__loan_name", "loan__user__username")


@admin.register(CollectionActivity)
class CollectionActivityAdmin(admin.ModelAdmin):
    list_display = ("case", "activity_type", "actor", "created_at")
    list_filter = ("activity_type",)


@admin.register(SettlementQuote)
class SettlementQuoteAdmin(admin.ModelAdmin):
    list_display = (
        "loan",
        "quote_type",
        "status",
        "total_amount",
        "valid_until",
        "generated_by",
    )
    list_filter = ("status", "quote_type")


@admin.register(InvestorPayout)
class InvestorPayoutAdmin(admin.ModelAdmin):
    list_display = ("investment", "amount", "payout_date", "status", "reference")
    list_filter = ("status",)


@admin.register(RateRevision)
class RateRevisionAdmin(admin.ModelAdmin):
    list_display = ("loan", "interest_rate", "effective_from", "reason", "created_by")
    list_filter = ("effective_from",)
    search_fields = ("loan__loan_name", "loan__user__username")


@admin.register(ApprovalChecklistItem)
class ApprovalChecklistItemAdmin(admin.ModelAdmin):
    list_display = (
        "approval",
        "title",
        "required",
        "status",
        "verified_by",
        "verified_at",
    )
    list_filter = ("status", "required")


class LoanDisbursementInline(admin.TabularInline):
    model = LoanDisbursement
    extra = 0
    fields = ("disbursement_number", "disbursement_date", "amount", "purpose", "status")
    ordering = ("disbursement_number",)
    readonly_fields = ("disbursement_number",)


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = (
        "loan_name",
        "user",
        "loan_type",
        "amount",
        "interest_rate",
        "status",
        "is_public",
        "created_at",
    )
    list_filter = ("status", "loan_type", "is_public", "created_at")
    search_fields = ("loan_name", "user__username", "user__email")
    fieldsets = (
        (
            "Loan Information",
            {
                "fields": (
                    "user",
                    "loan_name",
                    "loan_type",
                    "amount",
                    "interest_rate",
                    "interest_basis",
                    "tenure_years",
                    "emi",
                    "start_date",
                    "first_emi_date",
                    "status",
                )
            },
        ),
        (
            "Current Status",
            {"fields": ("remaining_balance", "total_interest_paid")},
        ),
    )
    date_hierarchy = "created_at"

    actions = ["export_to_csv"]
    inlines = [LoanDisbursementInline]

    def export_to_csv(self, request, queryset):
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = "attachment; filename=loans_report.csv"
        writer = csv.writer(response)
        writer.writerow(["Name", "Type", "Amount", "Rate", "Tenure", "Status"])
        for loan in queryset:
            writer.writerow(
                [
                    loan.loan_name,
                    loan.get_loan_type_display(),
                    loan.amount,
                    loan.interest_rate,
                    f"{loan.tenure_years}y",
                    loan.status,
                ]
            )
        return response

    export_to_csv.short_description = "Export Selected to CSV"


@admin.register(LoanDocument)
class LoanDocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "loan", "doc_type", "uploaded_at")
    list_filter = ("doc_type",)


@admin.register(Investment)
class InvestmentAdmin(admin.ModelAdmin):
    list_display = ("loan", "lender", "amount", "status", "created_at")
    list_filter = ("status", "created_at")


@admin.register(LoanNote)
class LoanNoteAdmin(admin.ModelAdmin):
    list_display = ("loan", "content_preview", "created_at")

    def content_preview(self, obj):
        return obj.content[:50] + "..." if len(obj.content) > 50 else obj.content


@admin.register(LoanDisbursement)
class LoanDisbursementAdmin(admin.ModelAdmin):
    list_display = (
        "loan",
        "disbursement_number",
        "disbursement_date",
        "amount",
        "purpose",
        "status",
    )
    list_filter = ("status", "purpose", "disbursement_date")
    search_fields = ("loan__loan_name", "loan__user__username")
    ordering = ("loan", "disbursement_number")
    list_display = (
        "loan",
        "disbursement_number",
        "disbursement_date",
        "amount",
        "purpose",
        "status",
    )


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = [
        "ticket_number",
        "user",
        "category",
        "subject",
        "status",
        "priority",
        "created_at",
    ]
    list_filter = ["status", "category", "priority"]
    search_fields = ["ticket_number", "subject", "message", "user__username"]
    readonly_fields = ["ticket_number", "created_at", "updated_at"]


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ["ticket", "user", "is_staff_reply", "created_at"]
    list_filter = ["is_staff_reply"]
    search_fields = ["ticket__ticket_number", "message"]
