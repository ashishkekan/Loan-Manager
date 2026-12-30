from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from loans.models import Loan, LoanRestructureRequest, WriteOffRecord
from accounts.tenant import scope_loans
from loans.portal_views import _pdf
from loans.restructuring import (
    can_manage_restructuring,
    create_restructure_request,
    review_restructure,
)


def _loan_for_request(request, loan_id):
    qs = scope_loans(Loan.objects.select_related("user"), request.user)
    return get_object_or_404(qs, pk=loan_id)


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError("Enter a valid effective date.")


@login_required
def loan_restructure(request, loan_id):
    loan = _loan_for_request(request, loan_id)
    if request.method == "POST":
        try:
            new_emi = request.POST.get("new_emi", "").strip()
            new_rate = request.POST.get("new_interest_rate", "").strip()
            request_obj = create_restructure_request(
                loan=loan,
                actor=request.user,
                request_type=request.POST.get("request_type", "combined"),
                effective_date=_date(request.POST.get("effective_date")),
                reason=request.POST.get("reason", ""),
                new_emi=Decimal(new_emi) if new_emi else None,
                new_tenure_years=(
                    int(request.POST["new_tenure_years"])
                    if request.POST.get("new_tenure_years")
                    else None
                ),
                moratorium_periods=int(request.POST.get("moratorium_periods") or 0),
                new_interest_rate=Decimal(new_rate) if new_rate else None,
            )
            messages.success(
                request, f"Restructuring request #{request_obj.pk} submitted."
            )
            return redirect("loan_restructure", loan_id=loan.pk)
        except (ValidationError, InvalidOperation, ValueError) as exc:
            messages.error(request, str(exc))
    return render(
        request,
        "loans/restructuring.html",
        {
            "loan": loan,
            "requests": loan.restructure_requests.select_related(
                "requested_by", "reviewed_by"
            ).prefetch_related("events"),
            "can_review": can_manage_restructuring(request.user),
            "today": date.today(),
            "loan_restructure_types": LoanRestructureRequest.TYPE_CHOICES,
        },
    )


@login_required
def review_loan_restructure(request, request_id):
    if request.method != "POST" or not can_manage_restructuring(request.user):
        raise Http404("Authorized review required.")
    item = get_object_or_404(LoanRestructureRequest, pk=request_id)
    try:
        review_restructure(
            item,
            actor=request.user,
            action=request.POST.get("action", ""),
            comments=request.POST.get("comments", ""),
        )
        messages.success(request, "Restructuring request updated.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("loan_restructure", loan_id=item.loan_id)


@login_required
def restructuring_sanction_letter(request, request_id):
    item = get_object_or_404(
        LoanRestructureRequest.objects.select_related("loan", "loan__user"),
        pk=request_id,
    )
    if (
        not request.user.is_staff
        and not can_manage_restructuring(request.user)
        and item.loan.user_id != request.user.id
    ):
        raise Http404("Loan access required.")
    if item.status not in {"approved", "applied"}:
        raise Http404("A revised sanction letter is available after approval.")
    return _pdf(
        "Revised Sanction Letter",
        item.loan,
        [
            ("Restructure request", f"#{item.pk}"),
            ("Restructure type", item.get_request_type_display()),
            ("Effective date", item.effective_date),
            ("Status", item.get_status_display()),
            ("Previous terms", item.old_terms),
            ("Revised terms", item.new_terms),
            ("Reason", item.reason),
        ],
    )


@login_required
def create_writeoff(request, loan_id):
    if request.method != "POST" or not can_manage_restructuring(request.user):
        raise Http404("Authorized write-off access required.")
    loan = get_object_or_404(Loan, pk=loan_id)
    try:
        amount = Decimal(request.POST.get("amount", "0"))
        if amount <= 0 or amount > loan.current_balance:
            raise ValidationError(
                "Write-off amount must be positive and no greater than outstanding balance."
            )
        WriteOffRecord.objects.update_or_create(
            loan=loan,
            defaults={
                "amount": amount,
                "write_off_date": _date(request.POST.get("write_off_date")),
                "reason": request.POST.get("reason", "").strip(),
                "status": "proposed",
            },
        )
        messages.success(request, "Write-off proposal saved for approval.")
    except (ValidationError, InvalidOperation) as exc:
        messages.error(request, str(exc))
    return redirect("loan_detail", pk=loan.pk)


@login_required
def review_writeoff(request, writeoff_id):
    if request.method != "POST" or not can_manage_restructuring(request.user):
        raise Http404("Authorized write-off access required.")
    record = get_object_or_404(
        WriteOffRecord.objects.select_related("loan"), pk=writeoff_id
    )
    action = request.POST.get("action")
    if action == "approve":
        record.status = "approved"
        record.approved_by = request.user
    elif action == "apply" and record.status == "approved":
        record.status = "applied"
        record.loan.status = "default"
        record.loan.save(update_fields=["status", "updated_at"])
    elif action == "reverse":
        record.status = "reversed"
    else:
        messages.error(request, "Invalid write-off transition.")
        return redirect("loan_detail", pk=record.loan_id)
    record.save(update_fields=["status", "approved_by", "updated_at"])
    messages.success(request, "Write-off status updated.")
    return redirect("loan_detail", pk=record.loan_id)
