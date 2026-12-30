import json
from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from loans.models import (
    FieldVisit,
    LegalCase,
    Loan,
    LoanTopUpRequest,
    OfflineCollectionEntry,
    PushSubscription,
    RefinanceRequest,
    RepossessionCase,
)
from accounts.tenant import scope_loans
from loans.restructuring import can_manage_restructuring
from loans.servicing import refinance_comparison, review_refinance, review_topup
from payments.services import process_emi_payment


def _owned_loan(request, loan_id):
    qs = scope_loans(Loan.objects.all(), request.user)
    return get_object_or_404(qs, pk=loan_id)


@login_required
def topup_request(request, loan_id):
    loan = _owned_loan(request, loan_id)
    if request.method == "POST":
        try:
            amount = Decimal(request.POST.get("requested_amount", "0"))
            if amount <= 0:
                raise ValidationError("Top-up amount must be greater than zero.")
            item = LoanTopUpRequest.objects.create(
                loan=loan,
                requested_by=request.user,
                requested_amount=amount,
                purpose=request.POST.get("purpose", "").strip(),
                reason=request.POST.get("reason", "").strip(),
            )
            messages.success(request, f"Top-up request #{item.pk} submitted.")
            return redirect("topup_request", loan_id=loan.pk)
        except (ValidationError, ValueError):
            messages.error(request, "Enter a valid top-up amount and purpose.")
    return render(
        request,
        "loans/topup_refinance.html",
        {
            "loan": loan,
            "mode": "topup",
            "topups": loan.topup_requests.select_related("reviewed_by"),
            "refinances": loan.refinance_outgoing.select_related("reviewed_by"),
        },
    )


@login_required
def refinance_request(request, loan_id):
    loan = _owned_loan(request, loan_id)
    comparison = refinance_comparison(
        loan,
        request.GET.get("proposed_rate") or None,
        request.GET.get("proposed_tenure_years") or None,
    )
    if request.method == "POST":
        try:
            rate = request.POST.get("proposed_rate", "").strip()
            tenure = request.POST.get("proposed_tenure_years", "").strip()
            item = RefinanceRequest.objects.create(
                source_loan=loan,
                requested_by=request.user,
                proposed_rate=Decimal(rate) if rate else None,
                proposed_tenure_years=int(tenure) if tenure else None,
                settlement_amount=loan.current_balance,
                monthly_saving=comparison["monthly_saving"],
                new_lender_name=request.POST.get("new_lender_name", "").strip(),
                reason=request.POST.get("reason", "").strip(),
            )
            messages.success(request, f"Refinance request #{item.pk} submitted.")
            return redirect("refinance_request", loan_id=loan.pk)
        except (ValidationError, ValueError):
            messages.error(request, "Enter valid refinance terms.")
    return render(
        request,
        "loans/topup_refinance.html",
        {
            "loan": loan,
            "mode": "refinance",
            "comparison": comparison,
            "topups": loan.topup_requests.select_related("reviewed_by"),
            "refinances": loan.refinance_outgoing.select_related("reviewed_by"),
        },
    )


@login_required
@require_POST
def review_topup_request(request, request_id):
    if not can_manage_restructuring(request.user):
        return JsonResponse({"error": "Permission denied"}, status=403)
    item = get_object_or_404(LoanTopUpRequest, pk=request_id)
    try:
        item = review_topup(
            item,
            actor=request.user,
            action=request.POST.get("action", ""),
            approved_amount=request.POST.get("approved_amount") or None,
            comments=request.POST.get("comments", ""),
        )
        messages.success(request, "Top-up request updated.")
    except (ValidationError, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("topup_request", loan_id=item.loan_id)


@login_required
@require_POST
def review_refinance_request(request, request_id):
    if not can_manage_restructuring(request.user):
        return JsonResponse({"error": "Permission denied"}, status=403)
    item = get_object_or_404(RefinanceRequest, pk=request_id)
    try:
        item = review_refinance(
            item,
            actor=request.user,
            action=request.POST.get("action", ""),
            comments=request.POST.get("comments", ""),
        )
        messages.success(request, "Refinance request updated.")
    except (ValidationError, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("refinance_request", loan_id=item.source_loan_id)


@login_required
def legal_recovery(request):
    if (
        not can_manage_restructuring(request.user)
        and getattr(getattr(request.user, "profile", None), "role", "")
        != "collection_officer"
    ):
        return redirect("dashboard")
    loans = scope_loans(Loan.objects.all(), request.user)
    cases = LegalCase.objects.select_related("loan", "assigned_to").filter(
        loan__in=loans
    )
    visits = FieldVisit.objects.select_related("loan", "officer").filter(
        loan__in=loans
    )[:50]
    repossessions = RepossessionCase.objects.select_related(
        "loan", "assigned_to"
    ).filter(loan__in=loans)
    return render(
        request,
        "loans/legal_recovery.html",
        {"cases": cases, "visits": visits, "repossessions": repossessions},
    )


@login_required
@require_POST
def create_legal_case(request, loan_id):
    if not can_manage_restructuring(request.user):
        return JsonResponse({"error": "Permission denied"}, status=403)
    loan = _owned_loan(request, loan_id)
    LegalCase.objects.update_or_create(
        loan=loan,
        defaults={
            "assigned_to_id": request.POST.get("assigned_to") or None,
            "notice_type": request.POST.get("notice_type", "Demand notice"),
            "notice_date": request.POST.get("notice_date") or None,
            "next_action_date": request.POST.get("next_action_date") or None,
            "notes": request.POST.get("notes", ""),
        },
    )
    return redirect("legal_recovery")


@login_required
@require_POST
def create_field_visit(request, loan_id):
    role = getattr(getattr(request.user, "profile", None), "role", "")
    if not request.user.is_staff and role not in {
        "collection_officer",
        "finance_officer",
    }:
        return JsonResponse({"error": "Permission denied"}, status=403)
    loan = _owned_loan(request, loan_id)
    FieldVisit.objects.create(
        loan=loan,
        officer_id=request.POST.get("officer") or request.user.pk,
        visit_date=request.POST.get("visit_date") or date.today(),
        location=request.POST.get("location", ""),
        outcome=request.POST.get("outcome", ""),
    )
    return redirect("legal_recovery")


@login_required
@require_POST
def create_repossession(request, loan_id):
    if not can_manage_restructuring(request.user):
        return JsonResponse({"error": "Permission denied"}, status=403)
    loan = _owned_loan(request, loan_id)
    RepossessionCase.objects.update_or_create(
        loan=loan,
        defaults={
            "assigned_to_id": request.POST.get("assigned_to") or request.user.pk,
            "asset_description": request.POST.get("asset_description", ""),
            "registration_number": request.POST.get("registration_number", ""),
            "estimated_value": Decimal(request.POST.get("estimated_value") or 0),
            "scheduled_date": request.POST.get("scheduled_date") or None,
            "notes": request.POST.get("notes", ""),
        },
    )
    return redirect("legal_recovery")


@login_required
def mobile_dashboard(request):
    loans = Loan.objects.filter(user=request.user).order_by("-created_at")
    return render(request, "mobile/dashboard.html", {"loans": loans})


@login_required
@require_POST
def save_push_subscription(request):
    payload = json.loads(request.body or "{}")
    endpoint = payload.get("endpoint")
    keys = payload.get("keys", {})
    if not endpoint or not keys.get("p256dh") or not keys.get("auth"):
        return JsonResponse({"error": "Invalid subscription"}, status=400)
    PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": request.user, "p256dh": keys["p256dh"], "auth": keys["auth"]},
    )
    return JsonResponse({"saved": True})


@login_required
@require_POST
def offline_collection_sync(request):
    payload = json.loads(request.body or "{}")
    entries = payload.get("entries", [])
    result = []
    for entry in entries:
        key = str(entry.get("request_key", "")).strip()
        loan = Loan.objects.filter(pk=entry.get("loan_id")).first()
        role = getattr(getattr(request.user, "profile", None), "role", "")
        operational = request.user.is_staff or role in {
            "collection_officer",
            "finance_officer",
            "loan_officer",
            "credit_manager",
        }
        if (
            not key
            or not loan
            or (not operational and loan.user_id != request.user.id)
            or (
                operational
                and not scope_loans(
                    Loan.objects.filter(pk=loan.pk), request.user
                ).exists()
            )
        ):
            result.append(
                {
                    "request_key": key,
                    "status": "failed",
                    "error": "Invalid loan or request key",
                }
            )
            continue
        try:
            offline, _ = OfflineCollectionEntry.objects.get_or_create(
                request_key=key,
                defaults={
                    "collector": request.user,
                    "loan": loan,
                    "amount": Decimal(str(entry["amount"])),
                    "collection_date": date.fromisoformat(entry["collection_date"]),
                    "remarks": entry.get("remarks", ""),
                },
            )
            from loans.accounting import schedule

            next_row = next(row for row in schedule(loan) if not row["is_paid"])
            payment = process_emi_payment(
                loan,
                payment_date=offline.collection_date,
                request_key=key,
                expected_period=int(entry.get("period", next_row["period"])),
                expected_amount=offline.amount,
            )
            offline.status = "synced"
            offline.synced_payment_id = payment.pk
            offline.error_message = ""
            offline.save(update_fields=["status", "synced_payment_id", "error_message"])
            result.append(
                {"request_key": key, "status": "synced", "payment_id": payment.pk}
            )
        except Exception as exc:
            offline.status = "failed"
            offline.error_message = str(exc)
            offline.save(update_fields=["status", "error_message"])
            result.append({"request_key": key, "status": "failed", "error": str(exc)})
    return JsonResponse({"results": result})
