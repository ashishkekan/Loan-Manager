from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from loans.accounting import outstanding, schedule
from loans.models import (
    Loan,
    LoanRestructureEvent,
    LoanRestructureRequest,
    RateRevision,
)
from loans.utils import add_periods, get_period_details

OPERATIONS_ROLES = {"credit_manager", "loan_officer", "finance_officer", "auditor"}


def can_manage_restructuring(user):
    return (
        user.is_staff
        or getattr(getattr(user, "profile", None), "role", "") in OPERATIONS_ROLES
    )


def create_restructure_request(
    *,
    loan,
    actor,
    request_type,
    effective_date,
    reason,
    new_emi=None,
    new_tenure_years=None,
    moratorium_periods=0,
    new_interest_rate=None,
):
    if actor.pk != loan.user_id and not can_manage_restructuring(actor):
        raise ValidationError(
            "Only the borrower or authorized operations users can request restructuring."
        )
    if loan.status == "closed":
        raise ValidationError("A closed loan cannot be restructured.")
    if not reason.strip():
        raise ValidationError("A restructuring reason is required.")
    if effective_date < loan.start_date:
        raise ValidationError("Effective date cannot precede the loan start date.")
    if new_emi is not None and Decimal(str(new_emi)) <= 0:
        raise ValidationError("New EMI must be greater than zero.")
    if new_interest_rate is not None and not (
        Decimal("0") <= Decimal(str(new_interest_rate)) <= Decimal("50")
    ):
        raise ValidationError("Interest rate must be between 0 and 50.")
    if int(moratorium_periods or 0) < 0 or int(moratorium_periods or 0) > 24:
        raise ValidationError("Moratorium must be between 0 and 24 periods.")
    old_terms = {
        "emi": str(loan.emi),
        "tenure_years": loan.tenure_years,
        "interest_rate": str(loan.interest_rate),
        "interest_basis": loan.interest_basis,
        "outstanding": str(outstanding(loan)),
    }
    new_terms = {
        "emi": str(new_emi or loan.emi),
        "tenure_years": int(new_tenure_years or loan.tenure_years),
        "interest_rate": str(new_interest_rate or loan.interest_rate),
        "moratorium_periods": int(moratorium_periods or 0),
    }
    if new_terms["tenure_years"] < 1 or new_terms["tenure_years"] > 50:
        raise ValidationError("Tenure must be between 1 and 50 years.")
    return LoanRestructureRequest.objects.create(
        loan=loan,
        requested_by=actor,
        request_type=request_type,
        effective_date=effective_date,
        new_emi=new_emi,
        new_tenure_years=new_tenure_years,
        moratorium_periods=int(moratorium_periods or 0),
        new_interest_rate=new_interest_rate,
        reason=reason.strip(),
        old_terms=old_terms,
        new_terms=new_terms,
        status="submitted",
    )


@transaction.atomic
def review_restructure(request_obj, *, actor, action, comments=""):
    if not can_manage_restructuring(actor):
        raise ValidationError("You do not have permission to review restructuring.")
    request_obj = (
        LoanRestructureRequest.objects.select_for_update()
        .select_related("loan")
        .get(pk=request_obj.pk)
    )
    if request_obj.status not in {"submitted", "under_review", "approved"}:
        raise ValidationError("This restructuring request is no longer reviewable.")
    if action not in {"under_review", "approve", "reject", "apply"}:
        raise ValidationError("Invalid restructuring action.")
    target = {
        "approve": "approved",
        "reject": "rejected",
        "under_review": "under_review",
        "apply": "applied",
    }[action]
    if action == "apply":
        if request_obj.status != "approved":
            raise ValidationError("Only an approved request can be applied.")
        apply_restructure(request_obj, actor=actor)
        return request_obj
    request_obj.status = target
    request_obj.reviewed_by = actor
    request_obj.review_comments = comments.strip()
    request_obj.save(
        update_fields=["status", "reviewed_by", "review_comments", "updated_at"]
    )
    LoanRestructureEvent.objects.create(
        request=request_obj,
        actor=actor,
        action=target,
        details={"comments": comments.strip()},
    )
    return request_obj


@transaction.atomic
def apply_restructure(request_obj, *, actor):
    if not can_manage_restructuring(actor):
        raise ValidationError("You do not have permission to apply restructuring.")
    request_obj = (
        LoanRestructureRequest.objects.select_for_update()
        .select_related("loan")
        .get(pk=request_obj.pk)
    )
    if request_obj.status != "approved":
        raise ValidationError("Only an approved restructuring request can be applied.")
    loan = Loan.objects.select_for_update().get(pk=request_obj.loan_id)
    paid = list(
        loan.payments.filter(status="paid").order_by("-payment_number", "-due_date")
    )
    last_period = paid[0].payment_number if paid else 0
    last_due = (
        paid[0].due_date if paid and paid[0].due_date else loan.schedule_start_date
    )
    _, periods_per_year = get_period_details(loan.emi_frequency)
    update_fields = [
        "restructure_version",
        "restructure_anchor_date",
        "restructure_anchor_period",
        "updated_at",
    ]
    if request_obj.new_emi is not None:
        loan.emi = request_obj.new_emi
        update_fields.append("emi")
    if request_obj.new_tenure_years is not None:
        loan.tenure_years = request_obj.new_tenure_years
        update_fields.append("tenure_years")
    if request_obj.new_interest_rate is not None:
        RateRevision.objects.update_or_create(
            loan=loan,
            effective_from=request_obj.effective_date,
            defaults={
                "interest_rate": request_obj.new_interest_rate,
                "reason": f"Restructure request #{request_obj.pk}: {request_obj.reason[:180]}",
                "created_by": actor,
            },
        )
    if request_obj.moratorium_periods:
        loan.restructure_anchor_period = last_period
        loan.restructure_anchor_date = add_periods(
            last_due, request_obj.moratorium_periods + 1, loan.emi_frequency
        )
    elif request_obj.new_emi is not None or request_obj.new_tenure_years is not None:
        loan.restructure_anchor_period = 0
        loan.restructure_anchor_date = None
    loan.restructure_version += 1
    loan.save(update_fields=update_fields)
    request_obj.status = "applied"
    request_obj.reviewed_by = actor
    request_obj.applied_at = timezone.now()
    request_obj.new_terms = {
        "emi": str(loan.emi),
        "tenure_years": loan.tenure_years,
        "interest_rate": str(loan.effective_interest_rate(request_obj.effective_date)),
        "moratorium_periods": request_obj.moratorium_periods,
        "anchor_date": (
            loan.restructure_anchor_date.isoformat()
            if loan.restructure_anchor_date
            else None
        ),
    }
    request_obj.save(
        update_fields=["status", "reviewed_by", "applied_at", "new_terms", "updated_at"]
    )
    LoanRestructureEvent.objects.create(
        request=request_obj,
        actor=actor,
        action="applied",
        details={
            "loan_version": loan.restructure_version,
            "terms": request_obj.new_terms,
        },
    )
    return request_obj
