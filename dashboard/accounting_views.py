import csv
import hashlib
from datetime import datetime
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from openpyxl import load_workbook

from accounts.models import BranchTarget, Company, EmployeeIncentive
from accounts.tenant import company_for
from loans.models import (
    BankTransaction,
    JournalEntry,
    JournalLine,
    LedgerAccount,
    TaxEntry,
)
from loans.models import CollectionCase, Loan
from payments.models import Payment

OPS_ROLES = {"credit_manager", "finance_officer", "auditor", "loan_officer"}


def _allowed(request):
    return (
        request.user.is_staff
        or getattr(getattr(request.user, "profile", None), "role", "") in OPS_ROLES
    )


def _company_queryset(request, queryset):
    company = company_for(request.user)
    if company:
        return queryset.filter(company=company)
    return queryset


def _active_company(request, raw_id=None):
    company = company_for(request.user)
    if company:
        return company
    if raw_id:
        return Company.objects.filter(pk=raw_id, active=True).first()
    return None


def ensure_chart_of_accounts(company):
    defaults = [
        ("1000", "Bank / Cash", "asset"),
        ("1100", "Loan Receivable", "asset"),
        ("1200", "TDS Receivable", "asset"),
        ("2000", "GST Payable", "liability"),
        ("2100", "TDS Payable", "liability"),
        ("3000", "Retained Earnings", "equity"),
        ("4000", "Interest Income", "income"),
        ("4100", "Late Fee Income", "income"),
        ("5000", "Incentive Expense", "expense"),
        ("5100", "Tax Expense", "expense"),
    ]
    for code, name, account_type in defaults:
        LedgerAccount.objects.get_or_create(
            company=company,
            code=code,
            defaults={"name": name, "account_type": account_type},
        )
    return LedgerAccount.objects.filter(company=company, active=True)


def _company_data(request):
    company = company_for(request.user)
    return company, Company.objects.filter(active=True) if request.user.is_staff else []


@login_required
def accounting_dashboard(request):
    if not _allowed(request):
        return redirect("dashboard")
    company, companies = _company_data(request)
    accounts = (
        ensure_chart_of_accounts(company) if company else LedgerAccount.objects.none()
    )
    entries_queryset = (
        _company_queryset(request, JournalEntry.objects.select_related("created_by"))
        .prefetch_related("lines__account")
        .order_by("-entry_date", "-id")
    )
    entries = entries_queryset[:50]
    transactions = _company_queryset(
        request, BankTransaction.objects.select_related("matched_line")
    ).order_by("-transaction_date", "-id")[:50]
    taxes_queryset = _company_queryset(request, TaxEntry.objects.all()).order_by(
        "-tax_date", "-id"
    )
    taxes = taxes_queryset[:50]
    incentives = (
        EmployeeIncentive.objects.filter(branch__company=company).select_related(
            "employee", "branch"
        )
        if company
        else EmployeeIncentive.objects.none()
    )
    totals = {
        "debit": entries_queryset.filter(status="posted").aggregate(
            v=Sum("lines__debit")
        )["v"]
        or 0,
        "credit": entries_queryset.filter(status="posted").aggregate(
            v=Sum("lines__credit")
        )["v"]
        or 0,
        "gst": taxes_queryset.filter(tax_type="gst").aggregate(v=Sum("tax_amount"))["v"]
        or 0,
        "tds": taxes_queryset.filter(tax_type="tds").aggregate(v=Sum("tax_amount"))["v"]
        or 0,
    }
    return render(
        request,
        "dashboard/accounting.html",
        {
            "company": company,
            "companies": companies,
            "accounts": accounts,
            "entries": entries,
            "transactions": transactions,
            "taxes": taxes,
            "incentives": incentives,
            "totals": totals,
        },
    )


@login_required
@require_POST
def create_journal_entry(request):
    if not _allowed(request):
        return redirect("dashboard")
    company = _active_company(request, request.POST.get("company_id"))
    try:
        amount = Decimal(request.POST.get("amount", "0"))
        debit_id = int(request.POST.get("debit_account"))
        credit_id = int(request.POST.get("credit_account"))
        entry_date = date.fromisoformat(request.POST.get("entry_date"))
        if amount <= 0 or debit_id == credit_id or not company:
            raise ValueError
        debit = get_object_or_404(LedgerAccount, pk=debit_id, company=company)
        credit = get_object_or_404(LedgerAccount, pk=credit_id, company=company)
        with transaction.atomic():
            entry = JournalEntry.objects.create(
                company=company,
                entry_date=entry_date,
                reference=request.POST.get("reference", ""),
                description=request.POST.get("description", "Journal entry"),
                status="posted",
                created_by=request.user,
            )
            JournalLine.objects.bulk_create(
                [
                    JournalLine(entry=entry, account=debit, debit=amount),
                    JournalLine(entry=entry, account=credit, credit=amount),
                ]
            )
        messages.success(request, "Balanced journal entry posted.")
    except (InvalidOperation, ValueError, TypeError):
        messages.error(request, "Enter valid date, accounts and amount.")
    return redirect("accounting_dashboard")


@login_required
@require_POST
def create_bank_transaction(request):
    if not _allowed(request):
        return redirect("dashboard")
    company = _active_company(request, request.POST.get("company_id"))
    try:
        BankTransaction.objects.create(
            company=company,
            transaction_date=date.fromisoformat(request.POST["transaction_date"]),
            reference=request.POST.get("reference", ""),
            description=request.POST["description"],
            amount=Decimal(request.POST["amount"]),
            direction=request.POST["direction"],
        )
        messages.success(request, "Bank transaction added for reconciliation.")
    except (KeyError, InvalidOperation, ValueError):
        messages.error(request, "Enter valid bank transaction details.")
    return redirect("accounting_dashboard")


@login_required
@require_POST
def match_bank_transaction(request, transaction_id):
    if not _allowed(request):
        return redirect("dashboard")
    transaction_obj = get_object_or_404(
        _company_queryset(request, BankTransaction.objects.all()), pk=transaction_id
    )
    line = get_object_or_404(
        JournalLine,
        pk=request.POST.get("journal_line_id"),
        entry__company=transaction_obj.company,
        entry__status="posted",
    )
    transaction_obj.matched_line = line
    transaction_obj.suggested_line = None
    transaction_obj.suggestion_score = 0
    transaction_obj.status = "matched"
    transaction_obj.save(
        update_fields=["matched_line", "suggested_line", "suggestion_score", "status"]
    )
    messages.success(request, "Bank transaction reconciled.")
    return redirect("accounting_dashboard")


def _parse_statement_date(value):
    if hasattr(value, "date"):
        return value.date() if callable(value.date) else value
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError("Unsupported statement date")


def _decimal_cell(value):
    text = str(value or "").strip().replace(",", "").replace("₹", "")
    if not text:
        return Decimal("0")
    return abs(Decimal(text.replace("(", "").replace(")", "")))


def _statement_rows(uploaded):
    name = uploaded.name.lower()
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        sheet = load_workbook(uploaded, read_only=True, data_only=True).active
        values = list(sheet.values)
        if not values:
            return []
        headers = [str(item or "").strip().lower() for item in values[0]]
        return [
            dict(zip(headers, row))
            for row in values[1:]
            if any(item not in (None, "") for item in row)
        ]
    if not name.endswith(".csv"):
        raise ValueError("Only CSV and XLSX files are supported")
    decoded = uploaded.read().decode("utf-8-sig")
    return list(csv.DictReader(decoded.splitlines()))


def _cell(row, *names):
    normalized = {
        str(key).strip().lower().replace(" ", "_"): value for key, value in row.items()
    }
    for name in names:
        if name in normalized and normalized[name] not in (None, ""):
            return normalized[name]
    return ""


def _statement_transaction(row):
    transaction_date = _parse_statement_date(
        _cell(row, "date", "transaction_date", "txn_date", "value_date")
    )
    reference = str(
        _cell(row, "reference", "ref", "utr", "transaction_id", "cheque_no")
    ).strip()
    description = (
        str(
            _cell(row, "description", "narration", "particulars", "remarks", "memo")
        ).strip()
        or reference
        or "Bank statement transaction"
    )
    debit = _decimal_cell(
        _cell(row, "debit", "withdrawal", "withdrawals", "debit_amount")
    )
    credit = _decimal_cell(_cell(row, "credit", "deposit", "deposits", "credit_amount"))
    if debit and credit:
        raise ValueError("A row cannot contain both debit and credit")
    if not debit and not credit:
        raw = str(_cell(row, "amount", "transaction_amount", "value")).strip()
        if not raw:
            raise ValueError("Amount is missing")
        signed = Decimal(
            raw.replace(",", "").replace("₹", "").replace("(", "-").replace(")", "")
        )
        direction, amount = (
            ("credit", signed) if signed >= 0 else ("debit", abs(signed))
        )
    else:
        direction, amount = ("debit", debit) if debit else ("credit", credit)
    if amount <= 0:
        raise ValueError("Amount must be positive")
    return transaction_date, reference, description, amount, direction


def _fingerprint(company, transaction_date, reference, description, amount, direction):
    raw = "|".join(
        str(item).strip().lower()
        for item in (
            company.pk,
            transaction_date,
            reference,
            description,
            amount,
            direction,
        )
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _suggestion_for(transaction_obj):
    desired_field = "debit" if transaction_obj.direction == "credit" else "credit"
    candidates = (
        JournalLine.objects.filter(
            entry__company=transaction_obj.company,
            entry__status="posted",
            **{
                f"{desired_field}": transaction_obj.amount,
                "bank_matches__isnull": True,
            },
        )
        .select_related("entry", "account")
        .order_by("-entry__entry_date", "-id")
    )
    best = None
    best_score = 0
    for line in candidates[:100]:
        days = abs((line.entry.entry_date - transaction_obj.transaction_date).days)
        if days > 7:
            continue
        score = 80 - days * 5
        if (
            transaction_obj.reference
            and transaction_obj.reference.lower()
            in (line.entry.reference or "").lower()
        ):
            score += 15
        if score > best_score:
            best, best_score = line, min(score, 100)
    return best, best_score


@login_required
@require_POST
def import_bank_statement(request):
    if not _allowed(request):
        return redirect("dashboard")
    company = _active_company(request, request.POST.get("company_id"))
    uploaded = request.FILES.get("statement")
    if not company or not uploaded:
        messages.error(request, "Select a company and upload a CSV/XLSX statement.")
        return redirect("accounting_dashboard")
    imported = skipped = failed = 0
    try:
        rows = _statement_rows(uploaded)
        if len(rows) > 10000:
            raise ValueError("Statement is limited to 10,000 rows")
        for row in rows:
            try:
                transaction_date, reference, description, amount, direction = (
                    _statement_transaction(row)
                )
                key = _fingerprint(
                    company, transaction_date, reference, description, amount, direction
                )
                item, created = BankTransaction.objects.get_or_create(
                    import_key=key,
                    defaults={
                        "company": company,
                        "transaction_date": transaction_date,
                        "reference": reference,
                        "description": description,
                        "amount": amount,
                        "direction": direction,
                        "import_source": uploaded.name,
                    },
                )
                if not created:
                    skipped += 1
                    continue
                suggestion, score = _suggestion_for(item)
                item.suggested_line, item.suggestion_score = suggestion, score
                item.save(update_fields=["suggested_line", "suggestion_score"])
                imported += 1
            except (InvalidOperation, ValueError, TypeError):
                failed += 1
        messages.success(
            request,
            f"Statement imported: {imported} new, {skipped} duplicate, {failed} invalid rows.",
        )
    except (UnicodeDecodeError, ValueError, TypeError):
        messages.error(
            request,
            "Could not read statement. Use a valid CSV or XLSX file with Date and Amount columns.",
        )
    return redirect("accounting_dashboard")


@login_required
@require_POST
def create_tax_entry(request):
    if not _allowed(request):
        return redirect("dashboard")
    company = _active_company(request, request.POST.get("company_id"))
    try:
        taxable = Decimal(request.POST["taxable_amount"])
        tax = Decimal(request.POST["tax_amount"])
        if not company or taxable < 0 or tax < 0:
            raise ValueError
        tax_type = request.POST["tax_type"]
        accounts = {item.code: item for item in ensure_chart_of_accounts(company)}
        debit_code, credit_code = (
            ("5100", "2000") if tax_type == "gst" else ("1200", "2100")
        )
        with transaction.atomic():
            entry = JournalEntry.objects.create(
                company=company,
                entry_date=date.fromisoformat(request.POST["tax_date"]),
                reference=request.POST.get("reference", ""),
                description=f"{tax_type.upper()} tax entry",
                status="posted",
                created_by=request.user,
            )
            JournalLine.objects.bulk_create(
                [
                    JournalLine(entry=entry, account=accounts[debit_code], debit=tax),
                    JournalLine(entry=entry, account=accounts[credit_code], credit=tax),
                ]
            )
            TaxEntry.objects.create(
                company=company,
                tax_type=tax_type,
                tax_date=entry.entry_date,
                reference=entry.reference,
                taxable_amount=taxable,
                tax_amount=tax,
                journal_entry=entry,
            )
        messages.success(request, "Tax entry posted with balanced journal lines.")
    except (KeyError, InvalidOperation, ValueError):
        messages.error(request, "Enter valid tax details.")
    return redirect("accounting_dashboard")


@login_required
@require_POST
def generate_incentives(request):
    if not _allowed(request):
        return redirect("dashboard")
    company = _active_company(request, request.POST.get("company_id"))
    if not company:
        messages.error(request, "Select a company first.")
        return redirect("accounting_dashboard")
    today = date.today()
    targets = BranchTarget.objects.filter(
        branch__company=company, period_start__lte=today, period_end__gte=today
    )
    created = 0
    for target in targets:
        employees = request.user.__class__.objects.filter(
            profile__branch=target.branch,
            profile__role__in={"loan_officer", "collection_officer", "finance_officer"},
        )
        allocated = (
            target.collection_target / employees.count() if employees.exists() else 0
        )
        for employee in employees:
            loans = Loan.objects.filter(
                collection_case__assigned_to=employee
            ).distinct()
            achieved = (
                Payment.objects.filter(
                    loan__in=loans,
                    payment_date__range=(target.period_start, target.period_end),
                    status="paid",
                ).aggregate(v=Sum("amount"))["v"]
                or 0
            )
            amount = (
                max(Decimal("0"), achieved - allocated) * target.incentive_rate / 100
            )
            EmployeeIncentive.objects.update_or_create(
                employee=employee,
                branch=target.branch,
                period_start=target.period_start,
                period_end=target.period_end,
                defaults={
                    "target_amount": allocated,
                    "achieved_amount": achieved,
                    "incentive_rate": target.incentive_rate,
                    "incentive_amount": amount,
                    "status": "proposed",
                },
            )
            created += 1
    messages.success(request, f"Generated {created} incentive records.")
    return redirect("accounting_dashboard")


@login_required
@require_POST
def update_incentive(request, incentive_id):
    if not _allowed(request):
        return redirect("dashboard")
    item = get_object_or_404(
        EmployeeIncentive, pk=incentive_id, branch__company=company_for(request.user)
    )
    action = request.POST.get("action")
    if action == "approve" and item.status == "proposed":
        item.status, item.approved_by = "approved", request.user
    elif action == "reject" and item.status in {"proposed", "approved"}:
        item.status = "rejected"
    elif action == "pay" and item.status == "approved":
        company = company_for(request.user)
        expense, bank = ensure_chart_of_accounts(company).get(
            code="5000"
        ), ensure_chart_of_accounts(company).get(code="1000")
        with transaction.atomic():
            entry = JournalEntry.objects.create(
                company=company,
                entry_date=date.today(),
                reference=f"INC-{item.pk}",
                description=f"Incentive payout: {item.employee.username}",
                status="posted",
                created_by=request.user,
            )
            JournalLine.objects.bulk_create(
                [
                    JournalLine(
                        entry=entry, account=expense, debit=item.incentive_amount
                    ),
                    JournalLine(
                        entry=entry, account=bank, credit=item.incentive_amount
                    ),
                ]
            )
            item.status, item.paid_by, item.paid_date = (
                "paid",
                request.user,
                date.today(),
            )
    else:
        messages.error(request, "Invalid incentive transition.")
        return redirect("accounting_dashboard")
    item.save()
    messages.success(request, "Incentive status updated.")
    return redirect("accounting_dashboard")


@login_required
def incentive_export(request):
    if not _allowed(request):
        return redirect("dashboard")
    rows = EmployeeIncentive.objects.filter(
        branch__company=company_for(request.user)
    ).select_related("employee", "branch")
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="incentive-ledger.csv"'
    writer = csv.writer(response)
    writer.writerow(
        [
            "Employee",
            "Branch",
            "Period",
            "Target",
            "Achieved",
            "Rate",
            "Incentive",
            "Status",
            "Paid date",
        ]
    )
    for item in rows:
        writer.writerow(
            [
                item.employee.username,
                item.branch.name,
                f"{item.period_start} to {item.period_end}",
                item.target_amount,
                item.achieved_amount,
                item.incentive_rate,
                item.incentive_amount,
                item.get_status_display(),
                item.paid_date or "",
            ]
        )
    return response
