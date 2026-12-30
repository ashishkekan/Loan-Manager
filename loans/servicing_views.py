from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from accounts.tenant import scope_loans
from loans.accounting import schedule, refresh_balance, outstanding
from loans.models import (
    CollectionCase,
    EMIBounce,
    InterestAdjustment,
    Loan,
    LoanClosureRequest,
    LoanConsent,
    LoanRenewalRequest,
    WriteOffRecovery,
)
from payments.models import Payment
from payments.models import PaymentAllocationRule
from dashboard.models import ActivityLog


def _loan(request, pk):
    return get_object_or_404(scope_loans(Loan.objects.all(), request.user), pk=pk)


@login_required
def servicing_dashboard(request, loan_id):
    loan = _loan(request, loan_id)
    rows = schedule(loan)
    return render(
        request,
        "loans/servicing.html",
        {
            "loan": loan,
            "rows": rows,
            "bounces": EMIBounce.objects.filter(payment__loan=loan),
            "adjustments": loan.interest_adjustments.all(),
            "closure": getattr(loan, "closure_request", None),
            "renewals": loan.renewal_requests.all(),
            "consents": loan.consents.all(),
            "allocation_rules": loan.allocation_rules.all(),
            "timeline": loan.activities.order_by("-created_at")[:30],
            "recoveries": (
                getattr(getattr(loan, "write_off", None), "recoveries", []).all()
                if getattr(loan, "write_off", None)
                else []
            ),
        },
    )


@login_required
@require_POST
def save_allocation_rules(request, loan_id):
    loan = _loan(request, loan_id)
    if not request.user.is_staff:
        return redirect("dashboard")
    components = [
        item
        for item in request.POST.getlist("component")
        if item in {"penalty", "interest", "principal"}
    ]
    PaymentAllocationRule.objects.filter(loan=loan).delete()
    for priority, component in enumerate(components, 1):
        PaymentAllocationRule.objects.create(
            loan=loan, priority=priority, component=component
        )
    messages.success(request, "Payment allocation priority saved.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
@require_POST
def bounce_payment(request, payment_id):
    payment = get_object_or_404(Payment.objects.select_related("loan"), pk=payment_id)
    loan = _loan(request, payment.loan_id)
    charge = Decimal(request.POST.get("bounce_charge") or 0)
    payment.status, payment.bounce_charge = "bounced", charge
    payment.save(update_fields=["status", "bounce_charge"])
    EMIBounce.objects.create(
        payment=payment,
        bounce_date=date.today(),
        bounce_charge=charge,
        retry_date=request.POST.get("retry_date") or None,
        status="retry_scheduled" if request.POST.get("retry_date") else "open",
        notes=request.POST.get("notes", ""),
    )
    from dashboard.utils import add_activity
    from loans.utils import create_notification

    create_notification(
        user=loan.user,
        title="EMI payment bounced",
        message=f"EMI {payment.payment_number} for {loan.loan_name} bounced. Review the retry date and charges.",
        notification_type="payment",
        loan=loan,
    )
    add_activity(
        loan.user,
        "emi_paid",
        f"EMI {payment.payment_number} bounced",
        loan,
        "Bounce and retry workflow created.",
    )
    refresh_balance(loan)
    messages.success(request, "EMI bounce recorded and retry workflow created.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
@require_POST
def reverse_payment(request, payment_id):
    payment = get_object_or_404(Payment.objects.select_related("loan"), pk=payment_id)
    loan = _loan(request, payment.loan_id)
    if not request.user.is_staff and payment.loan.user_id != request.user.id:
        return redirect("dashboard")
    payment.status, payment.reversal_reason = "reversed", request.POST.get("reason", "")
    payment.save(update_fields=["status", "reversal_reason"])
    refresh_balance(loan)
    messages.success(request, "Payment reversed; balance recalculated.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
@require_POST
def create_interest_adjustment(request, loan_id):
    loan = _loan(request, loan_id)
    InterestAdjustment.objects.create(
        loan=loan,
        adjustment_type=request.POST["adjustment_type"],
        amount=Decimal(request.POST["amount"]),
        effective_date=request.POST.get("effective_date") or date.today(),
        remarks=request.POST.get("remarks", ""),
    )
    messages.success(request, "Interest subsidy/rebate submitted for approval.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
@require_POST
def closure_request(request, loan_id):
    loan = _loan(request, loan_id)
    LoanClosureRequest.objects.update_or_create(
        loan=loan,
        defaults={
            "requested_by": request.user,
            "status": "requested",
            "remarks": request.POST.get("remarks", ""),
        },
    )
    messages.success(request, "Loan closure/NOC request submitted.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
@require_POST
def renewal_request(request, loan_id):
    loan = _loan(request, loan_id)
    score = max(
        0, 100 - min(loan.overdue_days, 60) - (20 if loan.status == "default" else 0)
    )
    LoanRenewalRequest.objects.create(
        loan=loan,
        requested_amount=Decimal(request.POST["requested_amount"]),
        eligibility_score=score,
    )
    messages.success(request, f"Renewal request submitted. Eligibility score: {score}.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
@require_POST
def save_consent(request, loan_id):
    loan = _loan(request, loan_id)
    consent, _ = LoanConsent.objects.update_or_create(
        user=request.user,
        loan=loan,
        consent_type=request.POST["consent_type"],
        defaults={
            "granted": request.POST.get("granted") == "1",
            "granted_at": timezone.now(),
        },
    )
    messages.success(request, "Consent preference saved.")
    return redirect("loan_servicing", loan_id=loan.pk)


@login_required
def loan_statement(request, loan_id):
    loan = _loan(request, loan_id)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = (
        f'attachment; filename="loan-{loan.pk}-statement.csv"'
    )
    response.write("Date,Type,Reference,Debit,Credit,Balance\n")
    for payment in loan.payments.order_by("payment_date", "payment_number"):
        response.write(
            f"{payment.payment_date},{payment.get_payment_type_display()},EMI-{payment.payment_number},{payment.amount},0,{payment.balance_after}\n"
        )
    for prepayment in loan.prepayments.order_by("prepayment_date"):
        response.write(
            f"{prepayment.prepayment_date},Prepayment,PREPAYMENT,{prepayment.amount},0,{outstanding(loan, prepayment.prepayment_date)}\n"
        )
    return response


@login_required
def payment_receipt(request, payment_id):
    payment = get_object_or_404(
        Payment.objects.select_related("loan", "loan__user"), pk=payment_id
    )
    _loan(request, payment.loan_id)
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    stream = BytesIO()
    pdf = canvas.Canvas(stream, pagesize=A4)
    pdf.setTitle(f"Payment receipt {payment.pk}")
    pdf.drawString(45, 800, "NexusLoan — Payment Receipt")
    lines = [
        f"Loan: {payment.loan.loan_name}",
        f"Borrower: {payment.loan.user.get_full_name() or payment.loan.user.username}",
        f"Receipt: EMI-{payment.payment_number}",
        f"Payment date: {payment.payment_date}",
        f"Amount: Rs. {payment.amount}",
        f"Principal: Rs. {payment.principal_component}",
        f"Interest: Rs. {payment.interest_component}",
        f"Late fee: Rs. {payment.late_fee_component}",
        f"Status: {payment.get_status_display()}",
    ]
    for index, line in enumerate(lines):
        pdf.drawString(45, 760 - index * 24, line)
    pdf.save()
    response = HttpResponse(stream.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="receipt-{payment.pk}.pdf"'
    return response


@login_required
@require_POST
def record_writeoff_recovery(request, loan_id):
    loan = _loan(request, loan_id)
    if not request.user.is_staff:
        return redirect("dashboard")
    writeoff = getattr(loan, "write_off", None)
    if not writeoff:
        messages.error(
            request, "Create and approve a write-off before recording recovery."
        )
        return redirect("loan_servicing", loan_id=loan.pk)
    amount = Decimal(request.POST.get("amount") or 0)
    if amount <= 0 or amount > writeoff.amount:
        messages.error(
            request, "Recovery amount must be positive and within the write-off amount."
        )
    else:
        WriteOffRecovery.objects.create(
            write_off=writeoff,
            recovery_date=date.today(),
            amount=amount,
            payment_reference=request.POST.get("reference", ""),
            remarks=request.POST.get("remarks", ""),
            created_by=request.user,
        )
        messages.success(request, "Recovery-after-write-off recorded.")
    return redirect("loan_servicing", loan_id=loan.pk)
