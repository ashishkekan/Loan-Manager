from decimal import Decimal

from django.conf import settings
from django.db import models


class Payment(models.Model):
    request_key = models.CharField(
        max_length=64, unique=True, null=True, blank=True, editable=False
    )
    STATUS_CHOICES = [
        ("paid", "Paid"),
        ("pending", "Pending"),
        ("overdue", "Overdue"),
        ("bounced", "Bounced"),
        ("reversed", "Reversed"),
    ]

    PAYMENT_MODE_CHOICES = [
        ("manual", "Manual"),
        ("auto_debit", "Auto Debit"),
        ("upi", "UPI"),
        ("netbanking", "Net Banking"),
    ]

    PAYMENT_TYPE_CHOICES = [
        ("emi", "EMI"),
        ("prepayment", "Prepayment"),
        ("foreclosure", "Foreclosure"),
    ]

    loan = models.ForeignKey(
        "loans.Loan", on_delete=models.CASCADE, related_name="payments"
    )
    payment_number = models.PositiveIntegerField(
        help_text="Sequential EMI number (1, 2, 3...)"
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    principal_component = models.DecimalField(max_digits=15, decimal_places=2)
    interest_component = models.DecimalField(max_digits=15, decimal_places=2)
    late_fee_component = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )
    balance_after = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        help_text="Remaining balance after this payment",
    )
    due_date = models.DateField()
    payment_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    payment_mode = models.CharField(
        max_length=20, choices=PAYMENT_MODE_CHOICES, default="manual"
    )
    payment_type = models.CharField(
        max_length=20, choices=PAYMENT_TYPE_CHOICES, default="emi"
    )
    regular_emi_amount = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )
    total_debit_amount = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )
    created_at = models.DateTimeField(auto_now_add=True)
    bounce_charge = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )
    reversal_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["payment_number"]
        unique_together = ["loan", "payment_number"]
        indexes = [
            models.Index(fields=["loan"]),
            models.Index(fields=["status"]),
            models.Index(fields=["payment_date"]),
            models.Index(fields=["loan", "status"]),
            models.Index(fields=["loan", "payment_number"]),
        ]

    def __str__(self):
        return f"EMI #{self.payment_number} — {self.loan.loan_name}"


class Prepayment(models.Model):
    request_key = models.CharField(
        max_length=64, unique=True, null=True, blank=True, editable=False
    )
    STATUS_CHOICES = [("paid", "Paid"), ("pending", "Pending")]

    PAYMENT_MODE_CHOICES = [("manual", "Manual"), ("auto_debit", "Auto Debit")]

    PAYMENT_TYPE_CHOICES = [
        ("prepayment", "Prepayment"),
        ("foreclosure", "Foreclosure"),
    ]
    loan = models.ForeignKey(
        "loans.Loan", on_delete=models.CASCADE, related_name="prepayments"
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    prepayment_date = models.DateField()
    months_reduced = models.PositiveIntegerField(
        default=0, help_text="Estimated number of months reduced from tenure"
    )
    interest_saved = models.DecimalField(
        max_digits=15,
        decimal_places=2,
        default=0,
        help_text="Estimated total interest saved",
    )
    payment_mode = models.CharField(
        max_length=20, choices=PAYMENT_MODE_CHOICES, default="manual"
    )
    payment_type = models.CharField(
        max_length=20, choices=PAYMENT_TYPE_CHOICES, default="prepayment"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="paid")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-prepayment_date"]

    def __str__(self):
        return f"Prepayment ₹{self.amount} — {self.loan.loan_name}"


class PartialPayment(models.Model):
    request_key = models.CharField(max_length=64, unique=True, editable=False)
    loan = models.ForeignKey(
        "loans.Loan", on_delete=models.CASCADE, related_name="partial_payments"
    )
    payment_number = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    fee_component = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    interest_component = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    principal_component = models.DecimalField(
        max_digits=15, decimal_places=2, default=0
    )
    payment_date = models.DateField()
    payment_mode = models.CharField(max_length=20, default="manual")
    status = models.CharField(
        max_length=20,
        choices=[("paid", "Paid"), ("reversed", "Reversed")],
        default="paid",
    )
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-id"]
        indexes = [
            models.Index(fields=["loan", "payment_number"]),
            models.Index(fields=["loan", "status"]),
        ]


class PaymentAllocationRule(models.Model):
    loan = models.ForeignKey(
        "loans.Loan",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="allocation_rules",
    )
    priority = models.PositiveSmallIntegerField(default=1)
    component = models.CharField(
        max_length=20,
        choices=[
            ("penalty", "Penalty"),
            ("interest", "Interest"),
            ("principal", "Principal"),
        ],
    )
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["priority"]
        constraints = [
            models.UniqueConstraint(
                fields=["loan", "component"], name="unique_payment_allocation_component"
            )
        ]
