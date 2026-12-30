from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from loans.accounting import outstanding
from loans.models import (
    Loan,
    LoanDisbursement,
    LoanTopUpRequest,
    RateRevision,
    RefinanceRequest,
)
from loans.restructuring import can_manage_restructuring


def _can_review(user):
    return can_manage_restructuring(user)


@transaction.atomic
def review_topup(item, *, actor, action, approved_amount=None, comments=""):
    if not _can_review(actor):
        raise ValidationError("Authorized credit staff required.")
    item = (
        LoanTopUpRequest.objects.select_for_update()
        .select_related("loan")
        .get(pk=item.pk)
    )
    if action not in {"under_review", "approve", "reject", "disburse"}:
        raise ValidationError("Invalid top-up transition.")
    if action == "disburse":
        if item.status != "approved":
            raise ValidationError("Only an approved top-up can be disbursed.")
        amount = Decimal(str(item.approved_amount or item.requested_amount))
        loan = Loan.objects.select_for_update().get(pk=item.loan_id)
        LoanDisbursement.objects.create(
            loan=loan,
            amount=amount,
            disbursement_date=timezone.localdate(),
            purpose="other",
            remarks=f"Top-up request #{item.pk}: {item.purpose}",
            status="released",
        )
        item.status = "disbursed"
    else:
        item.status = {
            "under_review": "under_review",
            "approve": "approved",
            "reject": "rejected",
        }[action]
        if action == "approve":
            amount = Decimal(str(approved_amount or item.requested_amount))
            if (
                amount <= 0
                or amount > item.loan.remaining_sanction_amount + item.requested_amount
            ):
                raise ValidationError("Approved top-up amount is invalid.")
            item.approved_amount = amount
    item.reviewed_by = actor
    item.review_comments = comments.strip()
    item.save(
        update_fields=[
            "status",
            "approved_amount",
            "reviewed_by",
            "review_comments",
            "updated_at",
        ]
    )
    return item


@transaction.atomic
def review_refinance(item, *, actor, action, comments=""):
    if not _can_review(actor):
        raise ValidationError("Authorized credit staff required.")
    item = (
        RefinanceRequest.objects.select_for_update()
        .select_related("source_loan")
        .get(pk=item.pk)
    )
    if action not in {"under_review", "approve", "reject", "apply"}:
        raise ValidationError("Invalid refinance transition.")
    if action == "apply":
        if item.status != "approved":
            raise ValidationError("Only an approved refinance can be applied.")
        if item.proposed_rate is not None:
            RateRevision.objects.update_or_create(
                loan=item.source_loan,
                effective_from=timezone.localdate(),
                defaults={
                    "interest_rate": item.proposed_rate,
                    "reason": f"Refinance request #{item.pk}: {item.reason[:180]}",
                    "created_by": actor,
                },
            )
        item.status = "disbursed"
    else:
        item.status = {
            "under_review": "under_review",
            "approve": "approved",
            "reject": "rejected",
        }[action]
    item.reviewed_by = actor
    item.review_comments = comments.strip()
    item.save(update_fields=["status", "reviewed_by", "review_comments", "updated_at"])
    return item


def refinance_comparison(loan, proposed_rate=None, proposed_tenure_years=None):
    current_balance = outstanding(loan)
    current_emi = loan.emi
    current_total = current_emi * loan.months_remaining
    rate = Decimal(
        str(proposed_rate if proposed_rate is not None else loan.interest_rate)
    )
    tenure = int(proposed_tenure_years or loan.tenure_years)
    periods = tenure * 12
    monthly_rate = rate / Decimal("1200")
    if monthly_rate:
        factor = (Decimal("1") + monthly_rate) ** periods
        new_emi = (current_balance * monthly_rate * factor / (factor - 1)).quantize(
            Decimal("0.01")
        )
    else:
        new_emi = (current_balance / periods).quantize(Decimal("0.01"))
    new_total = new_emi * periods
    return {
        "current_balance": current_balance,
        "current_emi": current_emi,
        "current_total_payable": current_total,
        "proposed_emi": new_emi,
        "proposed_total_payable": new_total,
        "monthly_saving": current_emi - new_emi,
        "total_saving": current_total - new_total,
    }
