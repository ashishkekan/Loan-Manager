"""Atomic recording of externally confirmed repayments (no bank transfer)."""

from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from loans.accounting import (
    ZERO,
    last_transaction_date,
    money,
    outstanding,
    refresh_balance,
    schedule,
)
from loans.utils import (
    calculate_remaining_periods,
    create_notification,
    get_period_details,
)
from payments.models import PartialPayment, Payment, Prepayment
from payments.models import PaymentAllocationRule


def allocate_payment_components(loan, received, penalty, interest, principal):
    """Apply the configured priority; the default is penalty, interest, principal."""
    rules = list(
        PaymentAllocationRule.objects.filter(loan=loan, active=True).order_by(
            "priority"
        )
    )
    if not rules:
        rules = list(
            PaymentAllocationRule.objects.filter(
                loan__isnull=True, active=True
            ).order_by("priority")
        )
    order = [rule.component for rule in rules] or ["penalty", "interest", "principal"]
    values = {
        "penalty": Decimal(str(penalty)),
        "interest": Decimal(str(interest)),
        "principal": Decimal(str(principal)),
    }
    remaining = Decimal(str(received))
    allocated = {key: Decimal("0") for key in values}
    for component in order + [key for key in values if key not in order]:
        allocated[component] = min(values[component], max(Decimal("0"), remaining))
        remaining -= allocated[component]
    return allocated["penalty"], allocated["interest"], allocated["principal"]


def _validate_date(loan, value):
    if value < last_transaction_date(loan) or value > timezone.localdate():
        raise ValueError(
            "Use a date on or after the last recorded transaction and no later than today."
        )


def _notify_closed(loan):
    if loan.status == "closed":
        create_notification(
            user=loan.user,
            title="Loan Fully Repaid",
            message=f"{loan.loan_name} has been fully repaid.",
            notification_type="loan",
            loan=loan,
        )


@transaction.atomic
def process_emi_payment(
    loan,
    payment_date=None,
    payment_mode="manual",
    payment_type="emi",
    *,
    request_key,
    expected_period,
    expected_amount=None,
):
    loan = loan.__class__.objects.select_for_update().get(pk=loan.pk)
    existing = Payment.objects.filter(request_key=request_key, loan=loan).first()
    if existing:
        return existing
    if not request_key:
        raise ValueError("Payment confirmation is required.")
    if payment_mode != "manual":
        raise ValueError("Automatic collection requires a verified bank integration.")
    payment_date = payment_date or timezone.localdate()
    _validate_date(loan, payment_date)
    rows = [r for r in schedule(loan) if not r["is_paid"]]
    if loan.status != "active" or not rows:
        raise ValueError("There is no outstanding installment to record.")
    row = rows[0]
    if row["period"] != expected_period:
        raise ValueError(
            "This installment has changed. Refresh the loan before confirming."
        )
    if row["due_date"] > payment_date:
        raise ValueError(
            "This installment is not due yet. Use prepayment for an early repayment."
        )
    if row["principal"] <= ZERO:
        raise ValueError(
            "The installment does not cover interest. Review the loan terms."
        )
    if row["principal"] > outstanding(loan, payment_date):
        raise ValueError(
            "Installment exceeds released outstanding principal. Refresh the loan."
        )
    from loans.services.advanced import calculate_late_charge

    late_fee = calculate_late_charge(
        loan, row["due_date"], row["total_debit"], as_of=payment_date
    )["total"]
    total_received = money(row["total_debit"] + late_fee)
    allocated_fee, allocated_interest, allocated_principal = (
        allocate_payment_components(
            loan, total_received, late_fee, row["interest"], row["principal"]
        )
    )
    if expected_amount is not None and money(expected_amount) not in {
        money(row["total_debit"]),
        total_received,
    }:
        raise ValueError(
            "The amount has changed. Refresh the loan before confirming payment."
        )
    payment, _ = Payment.objects.update_or_create(
        loan=loan,
        payment_number=row["period"],
        defaults=dict(
            request_key=request_key,
            amount=total_received,
            principal_component=allocated_principal,
            interest_component=allocated_interest,
            late_fee_component=allocated_fee,
            regular_emi_amount=row["total_debit"],
            total_debit_amount=total_received,
            balance_after=outstanding(loan, payment_date) - row["principal"],
            due_date=row["due_date"],
            payment_date=payment_date,
            payment_mode=payment_mode,
            payment_type=payment_type,
            status="paid",
        ),
    )
    refresh_balance(loan, close=True)
    _notify_closed(loan)
    from dashboard.utils import add_activity

    add_activity(
        loan.user,
        "emi_paid",
        f"Installment {payment.payment_number} recorded",
        loan,
        f"₹{payment.amount:,.2f} (late fee ₹{payment.late_fee_component:,.2f})",
    )
    return payment


@transaction.atomic
def process_prepayment(loan, amount, payment_date, *, request_key):
    loan = loan.__class__.objects.select_for_update().get(pk=loan.pk)
    existing = Prepayment.objects.filter(loan=loan, request_key=request_key).first()
    if existing:
        return existing
    _validate_date(loan, payment_date)
    amount = money(amount)
    balance = outstanding(loan, payment_date)
    if not request_key or loan.status != "active" or not ZERO < amount <= balance:
        raise ValueError(
            "Prepayment must be positive and cannot exceed released outstanding principal."
        )
    if any(not r["is_paid"] and r["due_date"] <= payment_date for r in schedule(loan)):
        raise ValueError("Record due installments before making a prepayment.")
    if loan.interest_basis == "actual_365" and amount == balance:
        latest = loan.payments.filter(status="paid").order_by("-due_date").first()
        if loan.interest_rate > 0 and (not latest or latest.due_date != payment_date):
            raise ValueError(
                "Daily-interest loans can be fully prepaid on an installment date "
                "after that installment is recorded. Otherwise accrued interest "
                "requires a separate settlement quote."
            )
    old = calculate_remaining_periods(
        balance, loan.interest_rate, loan.emi, loan.emi_frequency
    )
    new = calculate_remaining_periods(
        balance - amount, loan.interest_rate, loan.emi, loan.emi_frequency
    )
    months, _ = get_period_details(loan.emi_frequency)

    def interest_total(principal):
        _, ppy = get_period_details(loan.emi_frequency)
        total = ZERO
        for _ in range(1200):
            if principal <= ZERO:
                break
            interest = money(principal * loan.interest_rate / Decimal(ppy * 100))
            paid = min(principal, loan.emi - interest)
            if paid <= ZERO:
                raise ValueError("The installment must cover interest.")
            total += interest
            principal -= paid
        return total

    saved = max(ZERO, interest_total(balance) - interest_total(balance - amount))
    prepayment = Prepayment.objects.create(
        loan=loan,
        request_key=request_key,
        amount=amount,
        prepayment_date=payment_date,
        months_reduced=max(0, old - new) * months,
        interest_saved=saved,
        status="paid",
    )
    refresh_balance(loan, close=True)
    _notify_closed(loan)
    from dashboard.utils import add_activity

    add_activity(
        loan.user,
        "prepayment",
        "Prepayment recorded",
        loan,
        f"₹{prepayment.amount:,.2f}",
    )
    return prepayment


@transaction.atomic
def process_partial_payment(
    loan, amount, payment_date, *, request_key, expected_period, remarks=""
):
    loan = loan.__class__.objects.select_for_update().get(pk=loan.pk)
    existing = PartialPayment.objects.filter(request_key=request_key, loan=loan).first()
    if existing:
        return existing
    if not request_key or loan.status != "active":
        raise ValueError("A valid payment confirmation and active loan are required.")
    _validate_date(loan, payment_date)
    rows = [row for row in schedule(loan) if not row["is_paid"]]
    if not rows or rows[0]["period"] != expected_period:
        raise ValueError("The installment changed. Refresh the loan and try again.")
    row = rows[0]
    amount = money(amount)
    prior = sum(
        (
            p.amount
            for p in loan.partial_payments.filter(
                payment_number=row["period"], status="paid"
            )
        ),
        ZERO,
    )
    remaining = max(ZERO, row["total_debit"] - prior)
    if amount <= ZERO or amount > remaining:
        raise ValueError(
            "Partial payment must be positive and cannot exceed the remaining installment."
        )
    from loans.services.advanced import calculate_late_charge

    late = calculate_late_charge(
        loan, row["due_date"], row["total_debit"], as_of=payment_date
    )["total"]
    fee = min(amount, late)
    left = amount - fee
    interest = min(left, row["interest"])
    left -= interest
    principal = min(left, row["principal"])
    partial = PartialPayment.objects.create(
        loan=loan,
        request_key=request_key,
        payment_number=row["period"],
        amount=amount,
        fee_component=fee,
        interest_component=interest,
        principal_component=principal,
        payment_date=payment_date,
        remarks=remarks,
    )
    refresh_balance(loan)
    create_notification(
        user=loan.user,
        title="Partial payment recorded",
        message=f"₹{amount:,.2f} was allocated to installment #{row['period']}.",
        notification_type="payment",
        loan=loan,
    )
    return partial
