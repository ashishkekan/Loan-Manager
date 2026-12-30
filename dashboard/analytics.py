from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum, F, ExpressionWrapper, DurationField
from django.utils import timezone

from accounts.models import KYCDocument
from loans.models import CollectionCase, Loan, LoanApproval
from loans.accounting import schedule
from payments.models import Payment, Prepayment

ZERO = Decimal("0.00")


def month_starts(count=12, today=None):
    today = today or timezone.localdate()
    index = today.year * 12 + today.month - 1
    return [
        date((index - offset) // 12, (index - offset) % 12 + 1, 1)
        for offset in reversed(range(count))
    ]


def next_month(month):
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1)


def approval_funnel():
    labels = ["draft", "submitted", "under_review", "approved", "disbursed"]
    counts = {
        status: LoanApproval.objects.filter(status=status).count() for status in labels
    }
    submitted = (
        counts["submitted"]
        + counts["under_review"]
        + counts["approved"]
        + counts["disbursed"]
    )
    approved = counts["approved"] + counts["disbursed"]
    durations = []
    for approval in LoanApproval.objects.filter(
        submitted_at__isnull=False, reviewed_at__isnull=False
    ):
        durations.append(
            (approval.reviewed_at - approval.submitted_at).total_seconds() / 86400
        )
    return {
        "labels": labels,
        "counts": counts,
        "stages": [
            {
                "label": label.replace("_", " ").title(),
                "status": label,
                "count": counts[label],
            }
            for label in labels
        ],
        "conversion": {
            "submitted_to_approved": (
                round(approved / submitted * 100, 1) if submitted else 0
            )
        },
        "average_days": round(sum(durations) / len(durations), 1) if durations else 0,
    }


def principal_interest_chart(loans, months=12):
    starts = month_starts(months)
    rows = []
    for start in starts:
        end = next_month(start)
        payments = Payment.objects.filter(
            loan__in=loans, status="paid", payment_date__gte=start, payment_date__lt=end
        )
        rows.append(
            {
                "label": start.strftime("%b %Y"),
                "principal": str(
                    payments.aggregate(t=Sum("principal_component"))["t"] or ZERO
                ),
                "interest": str(
                    payments.aggregate(t=Sum("interest_component"))["t"] or ZERO
                ),
            }
        )
    return rows


def cash_flow_chart(loans, months=12):
    starts = month_starts(months)
    rows = []
    for start in starts:
        end = next_month(start)
        disbursed = sum(
            (
                item.amount
                for loan in loans
                for item in loan.disbursements.filter(
                    status="released",
                    disbursement_date__gte=start,
                    disbursement_date__lt=end,
                )
            ),
            ZERO,
        )
        collected = (
            Payment.objects.filter(
                loan__in=loans,
                status="paid",
                payment_date__gte=start,
                payment_date__lt=end,
            ).aggregate(t=Sum("amount"))["t"]
            or ZERO
        ) + sum(
            (
                item.amount
                for loan in loans
                for item in loan.prepayments.filter(
                    status="paid", prepayment_date__gte=start, prepayment_date__lt=end
                )
            ),
            ZERO,
        )
        rows.append(
            {
                "label": start.strftime("%b %Y"),
                "disbursed": str(disbursed),
                "collected": str(collected),
                "net": str(collected - disbursed),
            }
        )
    return rows


def dpd_aging(loans):
    buckets = {"current": 0, "1-30": 0, "31-60": 0, "61-90": 0, "90+": 0}
    amounts = {key: ZERO for key in buckets}
    today = timezone.localdate()
    for loan in loans:
        for row in schedule(loan):
            if row["is_paid"]:
                continue
            days = max(0, (today - row["due_date"]).days)
            key = (
                "current"
                if days == 0
                else (
                    "1-30"
                    if days <= 30
                    else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
                )
            )
            buckets[key] += 1
            amounts[key] += row["total_debit"]
    return [
        {"label": key, "count": buckets[key], "amount": str(amounts[key])}
        for key in buckets
    ]


def maturity_forecast(loans, months=12):
    starts = month_starts(months)
    rows = []
    balance = sum((loan.current_balance for loan in loans), ZERO)
    closure_dates = [
        row["due_date"]
        for loan in loans
        for row in schedule(loan)
        if not row["is_paid"]
    ]
    expected_closure = max(closure_dates).isoformat() if closure_dates else ""
    for start in starts:
        end = next_month(start)
        collections = ZERO
        principal = ZERO
        for loan in loans:
            for row in schedule(loan):
                if not row["is_paid"] and start <= row["due_date"] < end:
                    collections += row["total_debit"]
                    principal += row["principal"]
        balance = max(ZERO, balance - principal)
        rows.append(
            {
                "label": start.strftime("%b %Y"),
                "collections": str(collections),
                "outstanding": str(balance),
                "closure_date": expected_closure,
            }
        )
    return rows


def investor_risk_return(user=None):
    investments = (
        user.investments.select_related("loan")
        if user
        else __import__(
            "loans.models", fromlist=["Investment"]
        ).Investment.objects.select_related("loan")
    )
    by_grade = {}
    by_type = {}
    for investment in investments:
        grade = investment.loan.risk_grade
        bucket = by_grade.setdefault(
            grade, {"grade": grade, "amount": ZERO, "return": ZERO, "count": 0}
        )
        bucket["amount"] += investment.amount
        bucket["return"] += (
            investment.amount
            * investment.loan.expected_investor_return
            / Decimal("100")
        )
        bucket["count"] += 1
        label = investment.loan.get_loan_type_display()
        by_type[label] = by_type.get(label, ZERO) + investment.amount
    return {
        "risk": [
            {**row, "amount": str(row["amount"]), "return": str(row["return"])}
            for row in by_grade.values()
        ],
        "types": [
            {"label": label, "amount": str(amount)} for label, amount in by_type.items()
        ],
    }


def payment_heatmap(loans, days=42):
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    collected_by_day = {
        item["payment_date"]: item["total"]
        for item in Payment.objects.filter(
            loan__in=loans,
            status="paid",
            payment_date__gte=start,
            payment_date__lte=today,
        )
        .values("payment_date")
        .annotate(total=Sum("amount"))
    }
    overdue_by_day = {}
    # Generate each loan schedule once instead of once per heatmap day.
    for loan in loans:
        for row in schedule(loan):
            if row["is_overdue"] and start <= row["due_date"] <= today:
                overdue_by_day[row["due_date"]] = (
                    overdue_by_day.get(row["due_date"], 0) + 1
                )
    rows = []
    for offset in reversed(range(days)):
        day = today - timedelta(days=offset)
        rows.append(
            {
                "date": day.isoformat(),
                "label": day.strftime("%d %b"),
                "collected": str(collected_by_day.get(day, ZERO) or ZERO),
                "overdue": overdue_by_day.get(day, 0),
            }
        )
    return rows


def month_comparison(loans):
    today = timezone.localdate()
    this_start = today.replace(day=1)
    previous_end = this_start
    previous_start = (this_start - timedelta(days=1)).replace(day=1)

    def collected(start, end):
        return (
            Payment.objects.filter(
                loan__in=loans,
                status="paid",
                payment_date__gte=start,
                payment_date__lt=end,
            ).aggregate(t=Sum("amount"))["t"]
            or ZERO
        ) + sum(
            (
                item.amount
                for loan in loans
                for item in loan.prepayments.filter(
                    status="paid", prepayment_date__gte=start, prepayment_date__lt=end
                )
            ),
            ZERO,
        )

    current = collected(this_start, today + timedelta(days=1))
    previous = collected(previous_start, previous_end)
    return {
        "current": str(current),
        "previous": str(previous),
        "change": (
            round(float((current - previous) / previous * 100), 1)
            if previous
            else (100.0 if current else 0.0)
        ),
    }


def role_alerts(user, loans, is_operations):
    alerts = []
    overdue = sum(1 for loan in loans for row in schedule(loan) if row["is_overdue"])
    if overdue:
        alerts.append(
            {
                "level": "danger",
                "title": "Overdue installments",
                "message": f"{overdue} installment(s) need attention.",
                "url": "payment_dashboard",
            }
        )
    if is_operations:
        approvals = LoanApproval.objects.filter(
            status__in=["submitted", "under_review"]
        ).count()
        kyc = KYCDocument.objects.filter(status="pending").count()
        if approvals:
            alerts.append(
                {
                    "level": "warning",
                    "title": "Approval queue",
                    "message": f"{approvals} application(s) are waiting for review.",
                    "url": "approvals_dashboard",
                }
            )
        if kyc:
            alerts.append(
                {
                    "level": "warning",
                    "title": "KYC queue",
                    "message": f"{kyc} document(s) need verification.",
                    "url": "kyc_dashboard",
                }
            )
        followups = CollectionCase.objects.filter(
            status="promise_to_pay", next_action_date__lte=timezone.localdate()
        ).count()
        if followups:
            alerts.append(
                {
                    "level": "danger",
                    "title": "Collection follow-ups",
                    "message": f"{followups} promised follow-up(s) are due today.",
                    "url": "collections_dashboard",
                }
            )
    return alerts
