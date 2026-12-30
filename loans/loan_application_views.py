from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from loans.access import can_access
from loans.accounting import refresh_balance
from loans.models import (
    ApplicationChecklistItem,
    ApplicationParty,
    CreditAppraisal,
    DisbursementChecklistItem,
    DisbursementTranche,
    Loan,
    LoanApproval,
    LoanApplication,
    LoanDisbursement,
    SanctionVersion,
)
from loans.utils import calculate_emi


def _operator(user):
    return user.is_staff or getattr(getattr(user, "profile", None), "role", "") in {
        "loan_officer",
        "credit_manager",
        "finance_officer",
        "auditor",
    }


def _application(request, application_id):
    qs = LoanApplication.objects.select_related("applicant", "branch").prefetch_related(
        "parties", "checklist", "sanctions__tranches"
    )
    if not _operator(request.user):
        qs = qs.filter(applicant=request.user)
    return get_object_or_404(qs, pk=application_id)


def ensure_application_checklist(application):
    defaults = [
        "Identity/KYC documents",
        "Income proof",
        "Bank statement",
        "Address proof",
        "Loan agreement",
    ]
    if application.loan_type in {"home", "car"}:
        defaults.append("Property / asset papers")
    if application.loan_type == "business":
        defaults.append("Business registration and GST proof")
    return [
        ApplicationChecklistItem.objects.get_or_create(
            application=application, title=title
        )[0]
        for title in defaults
    ]


def application_detail(request, application_id=None):
    if application_id:
        application = _application(request, application_id)
    else:
        application = LoanApplication.objects.create(
            applicant=request.user, loan_name="New loan application"
        )
    ensure_application_checklist(application)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "save_details":
                for field in ["loan_name", "loan_type", "source", "referral_name"]:
                    if field in request.POST:
                        setattr(application, field, request.POST.get(field, ""))
                for field in [
                    "requested_amount",
                    "interest_rate",
                    "monthly_income",
                    "monthly_expenses",
                    "existing_obligations",
                    "property_value",
                ]:
                    if field in request.POST:
                        setattr(
                            application, field, Decimal(request.POST.get(field) or 0)
                        )
                for field in ["tenure_years", "applicant_age", "credit_score"]:
                    if field in request.POST:
                        setattr(application, field, int(request.POST.get(field) or 0))
                application.save()
                messages.success(request, "Application draft saved.")
            elif action == "add_party":
                if not _operator(request.user) and application.status != "draft":
                    raise ValueError("Only a draft application can be edited.")
                ApplicationParty.objects.create(
                    application=application,
                    party_type=request.POST["party_type"],
                    name=request.POST["name"],
                    phone=request.POST.get("phone", ""),
                    email=request.POST.get("email", ""),
                    pan_number=request.POST.get("pan_number", ""),
                    monthly_income=Decimal(request.POST.get("monthly_income") or 0),
                )
                messages.success(request, "Co-applicant/guarantor added.")
            elif action == "checklist":
                item = get_object_or_404(
                    ApplicationChecklistItem,
                    pk=request.POST["item_id"],
                    application=application,
                )
                if not _operator(request.user):
                    raise ValueError("Only operations users can verify documents.")
                item.status = request.POST.get("status", "pending")
                item.verified_by = request.user if item.status == "verified" else None
                item.verified_at = timezone.now() if item.status == "verified" else None
                item.save(update_fields=["status", "verified_by", "verified_at"])
            elif action == "disbursement_checklist":
                if not _operator(request.user):
                    raise ValueError(
                        "Only operations users can verify disbursement checklist."
                    )
                item = get_object_or_404(
                    DisbursementChecklistItem,
                    pk=request.POST["item_id"],
                    sanction__application=application,
                )
                item.status = request.POST.get("status", "pending")
                item.verified_by = request.user if item.status == "verified" else None
                item.verified_at = timezone.now() if item.status == "verified" else None
                item.save(update_fields=["status", "verified_by", "verified_at"])
            elif action == "appraise":
                if not _operator(request.user):
                    raise ValueError("Only a credit user can create an appraisal.")
                values = application.eligibility()
                appraisal, _ = CreditAppraisal.objects.get_or_create(
                    application=application
                )
                for key in [
                    "net_surplus",
                    "foir",
                    "ltv",
                    "eligible_amount",
                    "risk_grade",
                ]:
                    setattr(appraisal, key, values[key])
                appraisal.recommended_rate = max(
                    Decimal("0"),
                    application.interest_rate
                    - {
                        "A": Decimal("1"),
                        "B": Decimal("0"),
                        "C": Decimal("-1"),
                        "D": Decimal("-2"),
                    }[values["risk_grade"]],
                )
                appraisal.analyst_comments = request.POST.get("analyst_comments", "")
                appraisal.updated_by = request.user
                appraisal.save()
                messages.success(request, "Credit appraisal calculated.")
            elif action == "submit":
                if application.requested_amount <= 0 or application.monthly_income <= 0:
                    raise ValueError("Amount and monthly income are required.")
                duplicate = (
                    LoanApplication.objects.filter(
                        applicant=application.applicant,
                        loan_type=application.loan_type,
                        requested_amount=application.requested_amount,
                        status__in={"submitted", "under_review", "approved"},
                    )
                    .exclude(pk=application.pk)
                    .order_by("-created_at")
                    .first()
                )
                if duplicate:
                    application.duplicate_of = duplicate
                    application.save(update_fields=["duplicate_of", "updated_at"])
                    raise ValueError(
                        f"Possible duplicate application #{duplicate.pk} detected."
                    )
                application.status = "submitted"
                application.save(update_fields=["status", "updated_at"])
                messages.success(request, "Application submitted for review.")
            elif action == "under_review":
                if not _operator(request.user):
                    raise ValueError("Permission denied.")
                application.status = "under_review"
                application.save(update_fields=["status", "updated_at"])
            elif action == "sanction":
                if not _operator(request.user):
                    raise ValueError("Permission denied.")
                values = application.eligibility()
                amount = min(
                    Decimal(
                        request.POST.get("sanctioned_amount")
                        or values["eligible_amount"]
                    ),
                    values["eligible_amount"],
                )
                latest = application.sanctions.order_by("-version").first()
                sanction = SanctionVersion.objects.create(
                    application=application,
                    version=(latest.version + 1 if latest else 1),
                    sanctioned_amount=amount,
                    interest_rate=Decimal(
                        request.POST.get("sanction_rate") or application.interest_rate
                    ),
                    tenure_years=int(
                        request.POST.get("sanction_tenure") or application.tenure_years
                    ),
                    emi=calculate_emi(
                        amount,
                        Decimal(
                            request.POST.get("sanction_rate")
                            or application.interest_rate
                        ),
                        int(
                            request.POST.get("sanction_tenure")
                            or application.tenure_years
                        ),
                        "monthly",
                    ),
                    conditions=request.POST.get("conditions", ""),
                    created_by=request.user,
                )
                for title in [
                    "KYC verified",
                    "Sanction letter accepted",
                    "Mandate / bank account",
                    "Agreement signed",
                ]:
                    DisbursementChecklistItem.objects.create(
                        sanction=sanction, title=title
                    )
                messages.success(
                    request, f"Sanction version {sanction.version} created."
                )
            elif action == "approve_sanction":
                if not _operator(request.user):
                    raise ValueError("Permission denied.")
                sanction = get_object_or_404(
                    SanctionVersion,
                    pk=request.POST["sanction_id"],
                    application=application,
                )
                sanction.status, sanction.approved_by, sanction.approved_at = (
                    "approved",
                    request.user,
                    timezone.now(),
                )
                sanction.save(update_fields=["status", "approved_by", "approved_at"])
                application.status = "approved"
                application.save(update_fields=["status", "updated_at"])
                messages.success(request, "Sanction approved.")
            elif action == "add_tranche":
                sanction = get_object_or_404(
                    SanctionVersion,
                    pk=request.POST["sanction_id"],
                    application=application,
                    status="approved",
                )
                amount = Decimal(request.POST["amount"])
                if amount <= 0 or amount > sanction.sanctioned_amount - sum(
                    (
                        t.amount
                        for t in sanction.tranches.exclude(
                            status__in=["cancelled", "reversed"]
                        )
                    ),
                    Decimal("0"),
                ):
                    raise ValueError("Tranche exceeds sanctioned amount.")
                DisbursementTranche.objects.create(
                    sanction=sanction,
                    amount=amount,
                    planned_date=date.fromisoformat(request.POST["planned_date"]),
                    purpose=request.POST.get("purpose", ""),
                    requested_by=request.user,
                )
                messages.success(request, "Disbursement tranche created.")
            elif action in {
                "submit_tranche",
                "approve_tranche",
                "release_tranche",
                "reverse_tranche",
            }:
                tranche = get_object_or_404(
                    DisbursementTranche,
                    pk=request.POST["tranche_id"],
                    sanction__application=application,
                )
                if action == "submit_tranche":
                    tranche.status = "submitted"
                elif action == "approve_tranche":
                    if not _operator(request.user) or tranche.status != "submitted":
                        raise ValueError("Only submitted tranches can be approved.")
                    tranche.status, tranche.approved_by, tranche.approved_at = (
                        "approved",
                        request.user,
                        timezone.now(),
                    )
                elif action == "release_tranche":
                    if (
                        not _operator(request.user)
                        or tranche.status != "approved"
                        or tranche.sanction.disbursement_checklist.filter(
                            status="pending"
                        ).exists()
                    ):
                        raise ValueError(
                            "Tranche approval and checklist verification are required."
                        )
                    loan = application.converted_loan
                    if not loan:
                        loan = Loan.objects.create(
                            user=application.applicant,
                            loan_name=application.loan_name or "Loan",
                            loan_type=application.loan_type,
                            amount=tranche.sanction.sanctioned_amount,
                            interest_rate=tranche.sanction.interest_rate,
                            tenure_years=tranche.sanction.tenure_years,
                            emi=tranche.sanction.emi,
                            start_date=tranche.planned_date,
                            first_emi_date=tranche.planned_date,
                            status="active",
                        )
                        application.converted_loan = loan
                        application.status = "converted"
                        application.save(
                            update_fields=["converted_loan", "status", "updated_at"]
                        )
                        LoanApproval.objects.update_or_create(
                            loan=loan,
                            defaults={
                                "status": "approved",
                                "approved_amount": tranche.sanction.sanctioned_amount,
                                "comments": "Created from approved loan application",
                            },
                        )
                    disbursement = LoanDisbursement.objects.create(
                        loan=loan,
                        disbursement_date=tranche.planned_date,
                        amount=tranche.amount,
                        purpose="other",
                        remarks=tranche.purpose,
                        status="released",
                    )
                    tranche.released_disbursement, tranche.status = (
                        disbursement,
                        "released",
                    )
                    refresh_balance(loan)
                elif action == "reverse_tranche":
                    if (
                        not _operator(request.user)
                        or tranche.status != "released"
                        or not tranche.released_disbursement
                    ):
                        raise ValueError("Only a released tranche can be reversed.")
                    loan = tranche.released_disbursement.loan
                    if loan.payments.exists() or loan.prepayments.exists():
                        raise ValueError(
                            "A tranche with repayment history cannot be reversed."
                        )
                    tranche.released_disbursement.status = "cancelled"
                    tranche.released_disbursement.save(
                        update_fields=["status", "updated_at"]
                    )
                    tranche.status, tranche.reversal_reason = (
                        "reversed",
                        request.POST.get("reversal_reason", ""),
                    )
                    refresh_balance(loan)
                tranche.save()
                messages.success(request, "Disbursement workflow updated.")
        except (KeyError, InvalidOperation, ValueError):
            messages.error(
                request, "Please check the entered values and workflow permissions."
            )
        return redirect("loan_application_detail", application_id=application.pk)
    return render(
        request,
        "loans/application_detail.html",
        {
            "application": application,
            "eligibility": application.eligibility(),
            "checklist": application.checklist.all(),
            "appraisal": getattr(application, "appraisal", None),
            "sanctions": application.sanctions.prefetch_related(
                "disbursement_checklist", "tranches"
            ),
            "operator": _operator(request.user),
        },
    )
