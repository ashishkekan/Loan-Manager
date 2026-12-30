from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from loans.accounting import outstanding, schedule
from loans.models import (
    ApprovalChecklistItem,
    ApprovalHistory,
    CollectionActivity,
    CollectionCase,
    LateFeeRule,
    LoanApproval,
    SettlementQuote,
    SettlementPolicy,
)


def dpd_bucket(days):
    if days <= 0:
        return "current"
    if days <= 30:
        return "1-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


def overdue_rows(loan):
    today = timezone.localdate()
    return [
        row
        for row in schedule(loan)
        if row.get("is_overdue") and row["due_date"] < today
    ]


def get_or_create_collection_case(loan):
    rows = overdue_rows(loan)
    days = max(
        ((timezone.localdate() - row["due_date"]).days for row in rows), default=0
    )
    case, _ = CollectionCase.objects.get_or_create(loan=loan)
    case.dpd_bucket = dpd_bucket(days)
    case.outstanding_amount = outstanding(loan)
    if days > 0 and case.status == "resolved":
        case.status = "open"
    case.escalation_level = (
        0 if days <= 0 else 1 if days <= 30 else 2 if days <= 60 else 3
    )
    if days > 90 and loan.status == "active":
        loan.status = "default"
        loan.save(update_fields=["status"])
    case.save(
        update_fields=["dpd_bucket", "outstanding_amount", "status", "escalation_level"]
    )
    return case


def calculate_late_charge(loan, due_date, amount=None, rule=None, as_of=None):
    as_of = as_of or timezone.localdate()
    days_late = max(0, (as_of - due_date).days)
    rule = rule or LateFeeRule.objects.filter(active=True).order_by("id").first()
    if not rule or days_late <= rule.grace_days:
        return {
            "days_late": days_late,
            "fee": Decimal("0.00"),
            "penal_interest": Decimal("0.00"),
            "total": Decimal("0.00"),
        }
    base = Decimal(str(amount or loan.emi))
    fee = (
        Decimal(str(rule.fee_value))
        if rule.fee_type == "fixed"
        else (base * rule.fee_value / Decimal("100"))
    )
    penal = (
        base
        * rule.penal_interest_rate
        * Decimal(days_late - rule.grace_days)
        / Decimal("36500")
    )
    fee = fee.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    penal = penal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "days_late": days_late,
        "fee": fee,
        "penal_interest": penal,
        "total": fee + penal,
    }


@transaction.atomic
def transition_approval(
    loan, actor, status, comments="", rejection_reason="", assigned_to=None
):
    approval, _ = LoanApproval.objects.select_for_update().get_or_create(loan=loan)
    ensure_approval_checklist(approval)
    old = approval.status
    allowed = {
        "draft": {"submitted"},
        "submitted": {"under_review", "rejected"},
        "under_review": {"approved", "rejected"},
        "approved": {"disbursed"},
        "rejected": {"submitted"},
        "disbursed": set(),
    }
    if status not in allowed.get(old, set()):
        raise ValueError(f"Cannot move approval from {old} to {status}.")
    if (
        status in {"approved", "disbursed"}
        and approval.history.filter(
            actor=actor, to_status__in=["submitted", "under_review"]
        ).exists()
    ):
        raise ValueError(
            "Maker-checker control: a reviewer cannot approve a workflow they submitted or reviewed."
        )
    if (
        status in {"approved", "disbursed"}
        and approval.checklist.filter(required=True)
        .exclude(status__in=["verified", "not_applicable"])
        .exists()
    ):
        raise ValueError(
            "Complete all required approval checklist items before approval."
        )
    if status == "approved" and approval.current_level < approval.required_levels:
        status = "under_review"
        comments = f"Level {approval.current_level} approved; awaiting level {approval.current_level + 1}. {comments}".strip()
        approval.current_level += 1
    approval.status = status
    approval.comments = comments
    approval.rejection_reason = rejection_reason if status == "rejected" else ""
    approval.assigned_to = assigned_to or approval.assigned_to
    now = timezone.now()
    if status == "submitted":
        approval.submitted_at = now
    if status in {"approved", "rejected", "disbursed"}:
        approval.reviewed_at = now
    approval.save()
    ApprovalHistory.objects.create(
        approval=approval,
        from_status=old,
        to_status=status,
        actor=actor,
        comments=comments or rejection_reason,
    )
    return approval


def ensure_approval_checklist(approval):
    for title in [
        "Identity/KYC documents",
        "Income proof",
        "Bank account",
        "Loan agreement",
    ]:
        ApprovalChecklistItem.objects.get_or_create(approval=approval, title=title)
    return approval.checklist.all()


def create_settlement_quote(
    loan,
    generated_by=None,
    quote_type="foreclosure",
    valid_days=7,
    discount=Decimal("0"),
):
    principal = Decimal(str(outstanding(loan)))
    policy = SettlementPolicy.objects.filter(active=True).first()
    if policy and Decimal(
        str(discount)
    ) > principal * policy.max_discount_percent / Decimal("100"):
        raise ValueError(
            f"Discount exceeds the configured maximum of {policy.max_discount_percent}%."
        )
    overdue = overdue_rows(loan)
    accrued = sum(
        (Decimal(str(row.get("interest", 0))) for row in overdue), Decimal("0")
    )
    late_fee = sum(
        (
            calculate_late_charge(loan, row["due_date"], row.get("total_debit"))[
                "total"
            ]
            for row in overdue
        ),
        Decimal("0"),
    )
    total = max(Decimal("0"), principal + accrued + late_fee - Decimal(str(discount)))
    return SettlementQuote.objects.create(
        loan=loan,
        quote_type=quote_type,
        principal=principal,
        accrued_interest=accrued,
        late_fee=late_fee,
        discount=discount,
        total_amount=total,
        valid_until=timezone.localdate() + timedelta(days=valid_days),
        generated_by=generated_by,
    )


def record_collection_activity(
    case, actor, remarks, activity_type="note", promise_to_pay_date=None
):
    activity = CollectionActivity.objects.create(
        case=case,
        actor=actor,
        remarks=remarks,
        activity_type=activity_type,
        promise_to_pay_date=promise_to_pay_date,
    )
    if promise_to_pay_date:
        case.status = "promise_to_pay"
        case.promise_to_pay_date = promise_to_pay_date
        case.next_action_date = promise_to_pay_date
        case.save(update_fields=["status", "promise_to_pay_date", "next_action_date"])
    return activity
