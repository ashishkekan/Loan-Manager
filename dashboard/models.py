from django.contrib.auth.models import User
from django.db import models

from loans.models import Loan


class ActivityLog(models.Model):
    ACTIONS = [
        ("loan_created", "Loan Created"),
        ("loan_closed", "Loan Closed"),
        ("emi_paid", "EMI Paid"),
        ("prepayment", "Prepayment"),
        ("loan_updated", "Loan Updated"),
        ("auto_debit", "Auto Debit"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="activities")
    loan = models.ForeignKey(
        Loan, on_delete=models.CASCADE, null=True, blank=True, related_name="activities"
    )
    action = models.CharField(max_length=40, choices=ACTIONS)
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class SavedDashboardFilter(models.Model):
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="saved_dashboard_filters"
    )
    name = models.CharField(max_length=120)
    parameters = models.JSONField(default=dict)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name"], name="unique_dashboard_filter_name"
            )
        ]

    def __str__(self):
        return f"{self.user.username}: {self.name}"
