from django.conf import settings
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class Profile(models.Model):
    """Extended user profile with roles, KYC, and lending capacity."""

    ROLE_CHOICES = [
        ("guest", "Guest"),
        ("borrower", "Borrower"),
        ("lender", "Lender / Investor"),
        ("loan_officer", "Loan Officer"),
        ("credit_manager", "Credit Manager"),
        ("collection_officer", "Collection Officer"),
        ("finance_officer", "Finance Officer"),
        ("support_agent", "Support Agent"),
        ("auditor", "Auditor"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="guest")
    phone = models.CharField(max_length=15, blank=True, null=True)
    available_funds = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    kyc_verified = models.BooleanField(default=False)
    pan_number = models.CharField(max_length=10, blank=True, null=True)
    credit_score = models.PositiveIntegerField(
        default=750, help_text="CIBIL score approximation"
    )
    annual_income = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.get_full_name()} ({self.get_role_display()})"


class KYCDocument(models.Model):
    DOC_TYPES = [
        ("pan", "PAN"),
        ("aadhaar", "Aadhaar"),
        ("passport", "Passport"),
        ("address_proof", "Address proof"),
        ("income_proof", "Income proof"),
        ("bank_statement", "Bank statement"),
        ("other", "Other"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("verified", "Verified"),
        ("rejected", "Rejected"),
        ("expired", "Expired"),
    ]
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="kyc_documents"
    )
    doc_type = models.CharField(max_length=30, choices=DOC_TYPES)
    title = models.CharField(max_length=150)
    document_number = models.CharField(max_length=80, blank=True)
    file = models.FileField(upload_to="kyc_documents/%Y/%m/")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    expiry_date = models.DateField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    extracted_data = models.JSONField(default=dict, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="verified_kyc_documents",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def masked_number(self):
        if len(self.document_number) <= 4:
            return self.document_number
        return "*" * (len(self.document_number) - 4) + self.document_number[-4:]


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_or_update_user_profile(sender, instance, created, **kwargs):
    Profile.objects.get_or_create(user=instance)
