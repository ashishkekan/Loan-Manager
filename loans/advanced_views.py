from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import KYCDocument
from accounts.services import extract_kyc_data
from loans.access import staff_area
from loans.models import (
    ApprovalHistory,
    CollectionCase,
    Loan,
    LoanApproval,
    LoanDocument,
    SettlementQuote,
    SettlementApproval,
)
from accounts.tenant import scope_loans
from loans.services.advanced import (
    calculate_late_charge,
    create_settlement_quote,
    get_or_create_collection_case,
    overdue_rows,
    record_collection_activity,
    transition_approval,
)
from payments.models import Payment

User = get_user_model()


@staff_area("collections")
def collections_dashboard(request):
    loans = scope_loans(Loan.objects.select_related("user"), request.user).filter(
        status__in=["active", "default"]
    )
    cases = []
    for loan in loans:
        cases.append(get_or_create_collection_case(loan))
    cases.sort(
        key=lambda c: (-c.escalation_level, c.dpd_bucket, -float(c.outstanding_amount))
    )
    return render(
        request,
        "loans/collections_dashboard.html",
        {
            "cases": cases,
            "total": len(cases),
            "open_cases": sum(c.status in {"open", "promise_to_pay"} for c in cases),
        },
    )


@staff_area("collections")
@require_POST
def collection_activity(request, case_id):
    case = get_object_or_404(CollectionCase, pk=case_id)
    promise = request.POST.get("promise_to_pay_date") or None
    record_collection_activity(
        case,
        request.user,
        request.POST.get("remarks", ""),
        request.POST.get("activity_type", "note"),
        promise,
    )
    messages.success(request, "Collection activity recorded.")
    return redirect("collections_dashboard")


@staff_area("approval")
def approvals_dashboard(request):
    for loan in scope_loans(Loan.objects.all(), request.user):
        LoanApproval.objects.get_or_create(loan=loan)
    approvals = (
        LoanApproval.objects.filter(
            loan__in=scope_loans(Loan.objects.all(), request.user)
        )
        .select_related("loan", "loan__user", "assigned_to")
        .order_by("status", "-updated_at")
    )
    return render(request, "loans/approvals_dashboard.html", {"approvals": approvals})


@login_required
def submit_loan_for_approval(request, loan_id):
    loan = get_object_or_404(Loan, pk=loan_id)
    if not (request.user.is_staff or loan.user_id == request.user.pk):
        messages.error(request, "You cannot submit this loan.")
        return redirect("loan_list")
    try:
        transition_approval(
            loan, request.user, "submitted", request.POST.get("comments", "")
        )
        messages.success(request, "Loan submitted for review.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("loan_detail", pk=loan.pk)


@staff_area("approval")
@require_POST
def approval_transition(request, approval_id):
    approval = get_object_or_404(
        LoanApproval.objects.select_related("loan"), pk=approval_id
    )
    try:
        transition_approval(
            approval.loan,
            request.user,
            request.POST.get("status", ""),
            request.POST.get("comments", ""),
            request.POST.get("rejection_reason", ""),
        )
        messages.success(request, "Approval status updated.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("approvals_dashboard")


@staff_area("documents")
def kyc_dashboard(request):
    documents = KYCDocument.objects.select_related("user", "verified_by").order_by(
        "status", "-created_at"
    )
    return render(request, "loans/kyc_dashboard.html", {"documents": documents})


@login_required
def kyc_upload(request):
    if request.method == "POST":
        uploaded = request.FILES.get("file")
        if (
            not uploaded
            or not request.POST.get("doc_type")
            or not request.POST.get("title")
        ):
            messages.error(request, "Document type, title and file are required.")
        else:
            number = request.POST.get("document_number", "").strip()
            duplicate = (
                KYCDocument.objects.filter(
                    user=request.user,
                    doc_type=request.POST["doc_type"],
                    document_number=number,
                )
                .exclude(document_number="")
                .filter(status__in=["pending", "verified"])
                .exists()
            )
            if duplicate:
                messages.error(
                    request,
                    "A pending or verified document with this number already exists.",
                )
                return redirect("kyc_upload")
            extracted = extract_kyc_data(uploaded)
            uploaded.seek(0)
            KYCDocument.objects.create(
                user=request.user,
                doc_type=request.POST["doc_type"],
                title=request.POST["title"],
                document_number=number,
                file=uploaded,
                extracted_data={
                    **extracted,
                    "document_type": request.POST["doc_type"],
                    "document_number_masked": (
                        "*" * max(0, len(number) - 4) + number[-4:] if number else ""
                    ),
                },
            )
            messages.success(request, "KYC document uploaded for review.")
            return redirect("kyc_upload")
    return render(
        request,
        "loans/kyc_upload.html",
        {"documents": request.user.kyc_documents.all()},
    )


@staff_area("documents")
@require_POST
def kyc_review(request, document_id):
    document = get_object_or_404(KYCDocument, pk=document_id)
    status = request.POST.get("status")
    if status not in {"verified", "rejected"}:
        messages.error(request, "Invalid KYC status.")
        return redirect("kyc_dashboard")
    document.status = status
    document.rejection_reason = (
        request.POST.get("rejection_reason", "") if status == "rejected" else ""
    )
    document.verified_by = request.user
    document.verified_at = timezone.now()
    document.save(
        update_fields=["status", "rejection_reason", "verified_by", "verified_at"]
    )
    if status == "verified":
        KYCDocument.objects.filter(
            user=document.user, doc_type=document.doc_type
        ).exclude(pk=document.pk).filter(status="verified").update(status="expired")
        if document.doc_type in {"pan", "aadhaar", "passport"}:
            document.user.profile.kyc_verified = True
            document.user.profile.save(update_fields=["kyc_verified"])
    messages.success(request, "KYC document reviewed.")
    return redirect("kyc_dashboard")


@staff_area("reports")
def operations_dashboard(request):
    loans = scope_loans(Loan.objects.all(), request.user)
    approvals = LoanApproval.objects.filter(loan__in=loans)
    cases = CollectionCase.objects.filter(loan__in=loans)
    collected = Payment.objects.filter(status="paid").aggregate(total=Sum("amount"))[
        "total"
    ] or Decimal("0")
    overdue_amount = Decimal("0")
    for loan in loans:
        for row in overdue_rows(loan):
            overdue_amount += (
                row["total_debit"]
                + calculate_late_charge(loan, row["due_date"], row["total_debit"])[
                    "total"
                ]
            )
    expected_collection = collected + overdue_amount
    loan_types = [
        (label, loans.filter(loan_type=value).count())
        for value, label in Loan.LOAN_TYPE_CHOICES
    ]
    risk_grades = [
        (grade, sum(loan.risk_grade == grade for loan in loans))
        for grade in ["A", "B", "C", "D"]
    ]
    branch_performance = []
    for branch in set(
        loan.user.profile.branch
        for loan in loans
        if getattr(loan.user, "profile", None) and loan.user.profile.branch
    ):
        branch_loans = [
            loan for loan in loans if loan.user.profile.branch_id == branch.id
        ]
        branch_performance.append(
            (
                branch.name,
                len(branch_loans),
                sum((loan.current_balance for loan in branch_loans), Decimal("0")),
            )
        )
    employee_performance = []
    for employee in User.objects.filter(
        profile__role__in=[
            "loan_officer",
            "credit_manager",
            "collection_officer",
            "finance_officer",
        ]
    ):
        assigned = LoanApproval.objects.filter(assigned_to=employee).count()
        employee_performance.append(
            (employee.username, employee.profile.get_role_display(), assigned)
        )
    return render(
        request,
        "loans/operations_dashboard.html",
        {
            "total_loans": loans.count(),
            "active_loans": loans.filter(status="active").count(),
            "total_disbursed": sum(
                (loan.total_disbursed_amount for loan in loans), Decimal("0")
            ),
            "total_outstanding": sum(
                (loan.current_balance for loan in loans), Decimal("0")
            ),
            "overdue_cases": cases.exclude(dpd_bucket="current").count(),
            "approved_loans": approvals.filter(
                status__in=["approved", "disbursed"]
            ).count(),
            "recovery_rate": (
                round(float(collected / expected_collection * 100), 2)
                if expected_collection
                else 0
            ),
            "collection_efficiency": round(
                float(
                    collected
                    / (
                        sum(
                            (loan.total_disbursed_amount for loan in loans),
                            Decimal("0"),
                        )
                        or Decimal("1")
                    )
                    * 100
                ),
                2,
            ),
            "loan_types": loan_types,
            "risk_grades": risk_grades,
            "branch_performance": branch_performance,
            "employee_performance": employee_performance,
            "dpd": [
                (bucket, cases.filter(dpd_bucket=bucket).count())
                for bucket in ["current", "1-30", "31-60", "61-90", "90+"]
            ],
        },
    )


@staff_area("settlements")
def settlement_quote(request, loan_id):
    loan = get_object_or_404(scope_loans(Loan.objects.all(), request.user), pk=loan_id)
    quote = None
    if request.method == "POST":
        try:
            discount = Decimal(request.POST.get("discount", "0"))
            if discount < 0:
                raise ValueError
            quote = create_settlement_quote(
                loan,
                request.user,
                request.POST.get("quote_type", "foreclosure"),
                int(request.POST.get("valid_days", "7")),
                discount,
            )
            messages.success(request, "Estimated settlement quote generated.")
        except (InvalidOperation, ValueError):
            messages.error(request, "Enter valid settlement values.")
    return render(
        request, "loans/settlement_quote.html", {"loan": loan, "quote": quote}
    )


@staff_area("settlements")
@require_POST
def review_settlement(request, quote_id):
    quote = get_object_or_404(
        SettlementQuote.objects.select_related("loan").filter(
            loan__in=scope_loans(Loan.objects.all(), request.user)
        ),
        pk=quote_id,
    )
    action = request.POST.get("action")
    approval, _ = SettlementApproval.objects.get_or_create(
        quote=quote, defaults={"requested_by": request.user}
    )
    if action not in {"approve", "reject", "apply"}:
        messages.error(request, "Invalid settlement action.")
    elif action == "approve":
        approval.status = "approved"
        approval.reviewed_by = request.user
        approval.comments = request.POST.get("comments", "")
        approval.save()
        quote.status = "official"
        quote.save(update_fields=["status"])
        messages.success(request, "Settlement quote approved as official.")
    elif action == "reject":
        approval.status = "rejected"
        approval.reviewed_by = request.user
        approval.comments = request.POST.get("comments", "")
        approval.save()
        messages.success(request, "Settlement approval rejected.")
    elif approval.status != "approved":
        messages.error(request, "Only an approved settlement can be applied.")
    else:
        approval.status = "applied"
        approval.reviewed_by = request.user
        approval.save(update_fields=["status", "reviewed_by", "updated_at"])
        quote.status = "accepted"
        quote.save(update_fields=["status"])
        messages.success(request, "Settlement marked as applied.")
    return redirect("settlement_quote", loan_id=quote.loan_id)


@staff_area("documents")
def approval_history(request, approval_id):
    approval = get_object_or_404(LoanApproval, pk=approval_id)
    return render(
        request,
        "loans/approval_history.html",
        {"approval": approval, "history": approval.history.select_related("actor")},
    )


@staff_area("reports")
def investor_dashboard(request):
    users = User.objects.filter(profile__role="lender").select_related("profile")
    rows = []
    for user in users:
        investments = user.investments.all()
        rows.append(
            {
                "user": user,
                "count": investments.count(),
                "principal": investments.aggregate(total=Sum("amount"))["total"] or 0,
                "returned": investments.filter(status="returned").aggregate(
                    total=Sum("amount")
                )["total"]
                or 0,
                "available": user.profile.available_funds,
            }
        )
    return render(request, "loans/investor_dashboard.html", {"investors": rows})
