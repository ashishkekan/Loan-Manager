from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from loans.accounting import outstanding
from loans.models import Loan


def _loan_for_user(request, loan_id):
    qs = Loan.objects.select_related("user")
    if not request.user.is_staff:
        qs = qs.filter(user=request.user)
    return get_object_or_404(qs, pk=loan_id)


def _pdf(title, loan, rows):
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="{loan.loan_name.replace(" ", "_")}_{title.replace(" ", "_")}.pdf"'
    )
    doc = SimpleDocTemplate(
        response, pagesize=A4, rightMargin=0.55 * inch, leftMargin=0.55 * inch
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>NexusLoan — {title}</b>", styles["Title"]),
        Spacer(1, 0.2 * inch),
        Paragraph(f"Loan: {loan.loan_name}", styles["Normal"]),
        Paragraph(
            f"Customer: {loan.user.get_full_name() or loan.user.username}",
            styles["Normal"],
        ),
        Paragraph(f"Generated: {timezone.localdate():%d %b %Y}", styles["Normal"]),
        Spacer(1, 0.25 * inch),
    ]
    table = Table(
        [[str(k), str(v)] for k, v in rows], colWidths=[2.2 * inch, 4.3 * inch]
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#e8f5f2")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.extend(
        [
            table,
            Spacer(1, 0.25 * inch),
            Paragraph(
                "This document is generated from the NexusLoan ledger. Any official bank settlement or tax certificate must be issued by the lender.",
                styles["Italic"],
            ),
        ]
    )
    doc.build(story)
    return response


@login_required
def repayment_certificate(request, loan_id):
    loan = _loan_for_user(request, loan_id)
    paid = sum(
        (p.amount for p in loan.payments.filter(status="paid")), Decimal("0")
    ) + sum((p.amount for p in loan.prepayments.filter(status="paid")), Decimal("0"))
    return _pdf(
        "Repayment Certificate",
        loan,
        [
            ("Status", loan.get_status_display()),
            ("Total repaid", f"₹{paid:,.2f}"),
            ("Outstanding", f"₹{outstanding(loan):,.2f}"),
        ],
    )


@login_required
def interest_certificate(request, loan_id):
    loan = _loan_for_user(request, loan_id)
    interest = loan.payments.filter(status="paid").aggregate(
        total=Sum("interest_component")
    )["total"] or Decimal("0")
    return _pdf(
        "Interest Certificate",
        loan,
        [
            ("Financial year", str(timezone.localdate().year)),
            ("Interest paid", f"₹{interest:,.2f}"),
            ("Note", "Use lender-issued certificate for statutory filing."),
        ],
    )


@login_required
def outstanding_certificate(request, loan_id):
    loan = _loan_for_user(request, loan_id)
    return _pdf(
        "Outstanding Balance Certificate",
        loan,
        [
            ("Outstanding principal", f"₹{outstanding(loan):,.2f}"),
            ("Sanctioned amount", f"₹{loan.amount:,.2f}"),
            ("As of", str(timezone.localdate())),
        ],
    )


@login_required
def closure_certificate(request, loan_id):
    loan = _loan_for_user(request, loan_id)
    if loan.status != "closed" and outstanding(loan) > 0:
        raise Http404(
            "A closure certificate is available only after the loan is settled."
        )
    return _pdf(
        "Loan Closure Certificate",
        loan,
        [
            ("Closure status", "Closed / settled"),
            ("Closure date", str(loan.closed_date or timezone.localdate())),
            ("Outstanding", "₹0.00"),
        ],
    )


@login_required
def sanction_letter(request, loan_id):
    loan = _loan_for_user(request, loan_id)
    if not hasattr(loan, "approval") or loan.approval.status not in {
        "approved",
        "disbursed",
    }:
        raise Http404("A sanction letter is available only after approval.")
    return _pdf(
        "Sanction Letter",
        loan,
        [
            ("Approval status", loan.approval.get_status_display()),
            ("Sanctioned amount", f"₹{loan.amount:,.2f}"),
            ("Interest rate", f"{loan.interest_rate}%"),
            ("Tenure", f"{loan.tenure_years} years"),
            ("EMI", f"₹{loan.emi:,.2f}"),
            ("Conditions", "Subject to verified documents and lender terms."),
        ],
    )


@login_required
def investor_statement(request):
    if (
        getattr(getattr(request.user, "profile", None), "role", "") != "lender"
        and not request.user.is_staff
    ):
        raise Http404("Investor access required.")
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="Investor_Statement.pdf"'
    doc = SimpleDocTemplate(response, pagesize=A4)
    styles = getSampleStyleSheet()
    investments = request.user.investments.select_related("loan").prefetch_related(
        "payouts"
    )
    data = [["Loan", "Principal", "Payouts", "Status"]]
    for item in investments:
        payouts = sum((p.amount for p in item.payouts.all()), Decimal("0"))
        data.append(
            [
                item.loan.loan_name,
                f"₹{item.amount:,.2f}",
                f"₹{payouts:,.2f}",
                item.get_status_display(),
            ]
        )
    story = [
        Paragraph("<b>NexusLoan Investor Statement</b>", styles["Title"]),
        Paragraph(
            f"Investor: {request.user.get_full_name() or request.user.username}",
            styles["Normal"],
        ),
        Spacer(1, 0.25 * inch),
    ]
    table = Table(data, colWidths=[2.5 * inch, 1.3 * inch, 1.3 * inch, 1.2 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    return response
