from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from loans.accounting import schedule
from loans.models import InvestorPayout, Loan, WriteOffRecord
from accounts.tenant import scope_loans
from payments.models import Payment, Prepayment

ZERO = Decimal("0.00")


def _loan_scope(f):
    qs = (
        scope_loans(Loan.objects.select_related("user"), f["scope_user"])
        if f.get("scope_user")
        else Loan.objects.select_related("user")
    )
    if f.get("from_date_obj"):
        qs = qs.filter(start_date__gte=f["from_date_obj"])
    if f.get("to_date_obj"):
        qs = qs.filter(start_date__lte=f["to_date_obj"])
    if f.get("loan_type"):
        qs = qs.filter(loan_type=f["loan_type"])
    if f.get("status"):
        qs = qs.filter(status=f["status"])
    if f.get("user_id") and str(f["user_id"]).isdigit():
        qs = qs.filter(user_id=int(f["user_id"]))
    return qs


def _dpd_bucket(days):
    return (
        "Current"
        if days <= 0
        else (
            "1-30"
            if days <= 30
            else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
        )
    )


def _bucket_at(loan, as_of):
    overdue = []
    for row in schedule(loan):
        if row["is_paid"] or row["due_date"] > as_of:
            continue
        overdue.append(max(0, (as_of - row["due_date"]).days))
    return _dpd_bucket(max(overdue) if overdue else 0)


def portfolio_vintage(f):
    groups = defaultdict(
        lambda: {"loans": 0, "disbursed": ZERO, "outstanding": ZERO, "delinquent": 0}
    )
    for loan in _loan_scope(f):
        key = loan.start_date.strftime("%Y-%m")
        row = groups[key]
        row["loans"] += 1
        row["disbursed"] += loan.total_disbursed_amount
        row["outstanding"] += loan.current_balance
        row["delinquent"] += int(loan.is_overdue)
    return [
        {
            "vintage": key,
            **values,
            "delinquency_rate": (
                round(values["delinquent"] / values["loans"] * 100, 2)
                if values["loans"]
                else 0
            ),
        }
        for key, values in sorted(groups.items())
    ]


def roll_rate_analysis(f):
    as_of = timezone.localdate()
    previous = as_of - timedelta(days=30)
    rows = defaultdict(int)
    for loan in _loan_scope(f):
        rows[(_bucket_at(loan, previous), _bucket_at(loan, as_of))] += 1
    total_previous = defaultdict(int)
    for (from_bucket, _), count in rows.items():
        total_previous[from_bucket] += count
    return [
        {
            "from_bucket": from_bucket,
            "to_bucket": to_bucket,
            "loans": count,
            "roll_rate": (
                round(count / total_previous[from_bucket] * 100, 2)
                if total_previous[from_bucket]
                else 0
            ),
        }
        for (from_bucket, to_bucket), count in sorted(rows.items())
    ]


def yield_report(f):
    rows = []
    for loan in _loan_scope(f):
        payments = loan.payments.filter(status="paid")
        if f.get("from_date_obj"):
            payments = payments.filter(payment_date__gte=f["from_date_obj"])
        if f.get("to_date_obj"):
            payments = payments.filter(payment_date__lte=f["to_date_obj"])
        interest = payments.aggregate(t=Sum("interest_component"))["t"] or ZERO
        late_fee = payments.aggregate(t=Sum("late_fee_component"))["t"] or ZERO
        outstanding = loan.current_balance
        average_balance = (loan.total_disbursed_amount + outstanding) / Decimal("2")
        rows.append(
            {
                "loan": loan.loan_name,
                "disbursed": loan.total_disbursed_amount,
                "interest_collected": interest,
                "late_fees": late_fee,
                "average_balance": average_balance,
                "annualized_yield": (
                    round(float((interest / average_balance) * 100), 2)
                    if average_balance
                    else 0
                ),
            }
        )
    return rows


def profitability_report(f):
    rows = []
    for loan in _loan_scope(f):
        payments = loan.payments.filter(status="paid")
        if f.get("from_date_obj"):
            payments = payments.filter(payment_date__gte=f["from_date_obj"])
        if f.get("to_date_obj"):
            payments = payments.filter(payment_date__lte=f["to_date_obj"])
        interest = payments.aggregate(t=Sum("interest_component"))["t"] or ZERO
        late_fee = payments.aggregate(t=Sum("late_fee_component"))["t"] or ZERO
        payout_cost = (
            InvestorPayout.objects.filter(
                investment__loan=loan, status="paid"
            ).aggregate(t=Sum("amount"))["t"]
            or ZERO
        )
        revenue = interest + late_fee
        rows.append(
            {
                "loan": loan.loan_name,
                "interest_revenue": interest,
                "late_fee_revenue": late_fee,
                "investor_payout_cost": payout_cost,
                "net_profit": revenue - payout_cost,
            }
        )
    return rows


def writeoff_report(f):
    records = WriteOffRecord.objects.select_related("loan", "loan__user", "approved_by")
    if f.get("scope_user"):
        records = records.filter(loan_id__in=_loan_scope(f).values("pk"))
    if f.get("status"):
        records = records.filter(loan__status=f["status"])
    if f.get("from_date_obj"):
        records = records.filter(write_off_date__gte=f["from_date_obj"])
    if f.get("to_date_obj"):
        records = records.filter(write_off_date__lte=f["to_date_obj"])
    return [
        {
            "loan": item.loan.loan_name,
            "borrower": item.loan.user.get_full_name() or item.loan.user.username,
            "amount": item.amount,
            "date": item.write_off_date,
            "status": item.get_status_display(),
            "reason": item.reason,
        }
        for item in records
    ]


def investor_tax_statement(f, user=None):
    payouts = InvestorPayout.objects.filter(status="paid").select_related(
        "investment__loan", "investment__lender"
    )
    if user is not None:
        payouts = payouts.filter(investment__lender=user)
    if f.get("from_date_obj"):
        payouts = payouts.filter(payout_date__gte=f["from_date_obj"])
    if f.get("to_date_obj"):
        payouts = payouts.filter(payout_date__lte=f["to_date_obj"])
    groups = defaultdict(
        lambda: {"gross": ZERO, "tax": ZERO, "net": ZERO, "payments": 0}
    )
    for payout in payouts:
        year = payout.payout_date.year
        key = (
            f"FY {year}-{str(year + 1)[-2:]}"
            if payout.payout_date.month >= 4
            else f"FY {year - 1}-{str(year)[-2:]}"
        )
        groups[key]["gross"] += payout.amount
        groups[key]["tax"] += payout.tax_withheld
        groups[key]["net"] += payout.amount - payout.tax_withheld
        groups[key]["payments"] += 1
    return [{"financial_year": key, **values} for key, values in sorted(groups.items())]


REPORTS = {
    "vintage": ("Portfolio vintage", portfolio_vintage),
    "roll_rate": ("DPD roll-rate analysis", roll_rate_analysis),
    "yield": ("Yield report", yield_report),
    "profitability": ("Profitability report", profitability_report),
    "write_off": ("Write-off report", writeoff_report),
    "investor_tax": ("Investor tax statement", investor_tax_statement),
}
