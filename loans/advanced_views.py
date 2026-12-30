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
from loans.access import staff_area
from loans.models import (
    ApprovalHistory,
    CollectionCase,
    Loan,
    LoanApproval,
    LoanDocument,
    SettlementQuote,
)
from loans.services.advanced import (
    create_settlement_quote,
    get_or_create_collection_case,
    record_collection_activity,
    transition_approval,
)

User = get_user_model()


@staff_area("collections")
def collections_dashboard(request):
    loans = Loan.objects.select_related("user").filter(status__in=["active", "default"])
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
    for loan in Loan.objects.all():
        LoanApproval.objects.get_or_create(loan=loan)
    approvals = LoanApproval.objects.select_related(
        "loan", "loan__user", "assigned_to"
    ).order_by("status", "-updated_at")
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
            KYCDocument.objects.create(
                user=request.user,
                doc_type=request.POST["doc_type"],
                title=request.POST["title"],
                document_number=request.POST.get("document_number", ""),
                file=uploaded,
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
    loans = Loan.objects.all()
    approvals = LoanApproval.objects.all()
    cases = CollectionCase.objects.all()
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
            "dpd": [
                (bucket, cases.filter(dpd_bucket=bucket).count())
                for bucket in ["current", "1-30", "31-60", "61-90", "90+"]
            ],
        },
    )


@staff_area("settlements")
def settlement_quote(request, loan_id):
    loan = get_object_or_404(Loan, pk=loan_id)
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
