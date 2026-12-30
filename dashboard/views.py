from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Avg, Count, DecimalField, Q, Sum
from django.db.models.functions import Coalesce
from datetime import date, timedelta

from django.utils import timezone
from django.views.generic import ListView, TemplateView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
import json
from io import BytesIO

from dashboard.models import ActivityLog, SavedDashboardFilter
from accounts.models import Branch, BranchTarget, Company, KYCDocument
from accounts.tenant import company_for, scope_loans
from loans.models import CollectionCase, Loan, LoanApproval, LoanDisbursement
from loans.utils import add_periods, generate_projected_schedule
from payments.models import Payment, Prepayment
from dashboard.analytics import (
    approval_funnel,
    cash_flow_chart,
    dpd_aging,
    investor_risk_return,
    maturity_forecast,
    month_comparison,
    payment_heatmap,
    principal_interest_chart,
    role_alerts,
)

User = get_user_model()


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/dashboard.html"

    def get_context_data(self, **kwargs):
        from loans.accounting import outstanding, schedule, ZERO

        context = super().get_context_data(**kwargs)
        role = getattr(getattr(self.request.user, "profile", None), "role", "borrower")
        is_operations = self.request.user.is_staff or role in {
            "credit_manager",
            "collection_officer",
            "finance_officer",
            "auditor",
            "loan_officer",
        }
        loans = scope_loans(
            Loan.objects.select_related("user").all(), self.request.user
        )
        filter_values = {
            "from_date": self.request.GET.get("from_date", "").strip(),
            "to_date": self.request.GET.get("to_date", "").strip(),
            "branch": self.request.GET.get("branch", "").strip(),
            "loan_type": self.request.GET.get("loan_type", "").strip(),
            "status": self.request.GET.get("status", "").strip(),
            "approval_status": self.request.GET.get("approval_status", "").strip(),
            "dpd_bucket": self.request.GET.get("dpd_bucket", "").strip(),
            "risk_grade": self.request.GET.get("risk_grade", "").strip(),
        }
        try:
            if filter_values["from_date"]:
                loans = loans.filter(
                    start_date__gte=date.fromisoformat(filter_values["from_date"])
                ).all()
            if filter_values["to_date"]:
                loans = loans.filter(
                    start_date__lte=date.fromisoformat(filter_values["to_date"])
                ).all()
        except ValueError:
            filter_values["from_date"] = filter_values["to_date"] = ""
        if filter_values["branch"]:
            try:
                loans = loans.filter(
                    user__profile__branch_id=int(filter_values["branch"])
                )
            except (TypeError, ValueError):
                filter_values["branch"] = ""
        if filter_values["loan_type"] in dict(Loan.LOAN_TYPE_CHOICES):
            loans = loans.filter(loan_type=filter_values["loan_type"])
        elif filter_values["loan_type"]:
            filter_values["loan_type"] = ""
        if filter_values["status"] in dict(Loan.STATUS_CHOICES):
            loans = loans.filter(status=filter_values["status"])
        elif filter_values["status"]:
            filter_values["status"] = ""
        if filter_values["approval_status"] not in dict(LoanApproval.STATUS_CHOICES):
            filter_values["approval_status"] = ""
        elif is_operations:
            loans = loans.filter(approval__status=filter_values["approval_status"])
        loans = list(loans)
        if filter_values["risk_grade"] not in {"A", "B", "C", "D"}:
            filter_values["risk_grade"] = ""
        if filter_values["risk_grade"]:
            loans = [
                loan for loan in loans if loan.risk_grade == filter_values["risk_grade"]
            ]
        valid_buckets = {"current", "1-30", "31-60", "61-90", "90+"}
        if filter_values["dpd_bucket"] not in valid_buckets:
            filter_values["dpd_bucket"] = ""
        if filter_values["dpd_bucket"] and filter_values["dpd_bucket"] in valid_buckets:
            today = timezone.localdate()

            def loan_in_bucket(loan):
                for row in schedule(loan):
                    if row["is_paid"]:
                        continue
                    days = max(0, (today - row["due_date"]).days)
                    bucket = (
                        "current"
                        if days == 0
                        else (
                            "1-30"
                            if days <= 30
                            else (
                                "31-60"
                                if days <= 60
                                else "61-90" if days <= 90 else "90+"
                            )
                        )
                    )
                    if bucket == filter_values["dpd_bucket"]:
                        return True
                return False

            loans = [loan for loan in loans if loan_in_bucket(loan)]
        payments = (
            Payment.objects.filter(loan__in=loans, status="paid")
            .select_related("loan")
            .order_by("-payment_date", "-pk")
        )
        prepays = Prepayment.objects.filter(loan__in=loans, status="paid")
        due = [row for loan in loans for row in schedule(loan) if not row["is_paid"]]
        due.sort(key=lambda row: row["due_date"])
        for loan in loans:
            loan.display_balance = outstanding(loan)
            loan.paid_total = sum(
                (p.amount for p in loan.payments.filter(status="paid")), ZERO
            ) + sum((p.amount for p in loan.prepayments.filter(status="paid")), ZERO)
            loan.repayment_percent = (
                round(
                    float(
                        (loan.paid_total / (loan.total_disbursed_amount or ZERO)) * 100
                    ),
                    1,
                )
                if loan.total_disbursed_amount
                else 0
            )
        # Calendar buckets retain empty months and include only settled transactions.
        from datetime import date

        today = timezone.localdate()
        month_index = today.year * 12 + today.month - 1
        months = [
            date((month_index - offset) // 12, (month_index - offset) % 12 + 1, 1)
            for offset in reversed(range(12))
        ]
        monthly = {month.strftime("%Y-%m"): ZERO for month in months}
        for paid_on, amount in list(
            payments.values_list("payment_date", "amount")
        ) + list(prepays.values_list("prepayment_date", "amount")):
            if paid_on is None:
                continue
            key = paid_on.strftime("%Y-%m")
            if key in monthly and paid_on <= today:
                monthly[key] += amount
        context["repayment_trend"] = [
            {
                "label": month.strftime("%b %Y"),
                "amount": str(monthly[month.strftime("%Y-%m")]),
            }
            for month in months
        ]
        recovery_months = []
        for month in months[-6:]:
            next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
            collected = (
                payments.filter(
                    payment_date__gte=month, payment_date__lt=next_month
                ).aggregate(total=Sum("amount"))["total"]
                or ZERO
            )
            overdue_amount = sum(
                (
                    row["total_debit"]
                    for loan in loans
                    for row in schedule(loan)
                    if row["is_overdue"] and month <= row["due_date"] < next_month
                ),
                ZERO,
            )
            recovery_months.append(
                {
                    "label": month.strftime("%b"),
                    "collected": str(collected),
                    "overdue": str(overdue_amount),
                }
            )
        pending_approvals = (
            LoanApproval.objects.filter(
                status__in=["submitted", "under_review"]
            ).count()
            if is_operations
            else 0
        )
        pending_kyc = (
            KYCDocument.objects.filter(status="pending").count() if is_operations else 0
        )
        branch_performance = []
        if is_operations:
            for branch in Branch.objects.filter(active=True):
                branch_loans = [
                    loan
                    for loan in loans
                    if getattr(getattr(loan.user, "profile", None), "branch_id", None)
                    == branch.pk
                ]
                branch_performance.append(
                    {
                        "name": branch.name,
                        "count": len(branch_loans),
                        "outstanding": str(
                            sum((loan.display_balance for loan in branch_loans), ZERO)
                        ),
                    }
                )
        employee_performance = []
        if is_operations:
            staff_roles = [
                "loan_officer",
                "credit_manager",
                "collection_officer",
                "finance_officer",
            ]
            for employee in User.objects.filter(
                profile__role__in=staff_roles
            ).select_related("profile"):
                employee_performance.append(
                    {
                        "name": employee.get_full_name() or employee.username,
                        "role": employee.profile.get_role_display(),
                        "approvals": LoanApproval.objects.filter(
                            assigned_to=employee
                        ).count(),
                        "collections": CollectionCase.objects.filter(
                            assigned_to=employee, status__in=["open", "promise_to_pay"]
                        ).count(),
                    }
                )
        investor_analytics = None
        if role == "lender":
            investments = self.request.user.investments.select_related("loan")
            by_type = {}
            for investment in investments:
                label = investment.loan.get_loan_type_display()
                by_type[label] = by_type.get(label, ZERO) + investment.amount
            investor_analytics = {
                "count": investments.count(),
                "principal": sum((item.amount for item in investments), ZERO),
                "scheduled": sum(
                    (
                        p.amount
                        for item in investments
                        for p in item.payouts.filter(status="scheduled")
                    ),
                    ZERO,
                ),
                "by_type": [
                    {"label": label, "amount": str(amount)}
                    for label, amount in by_type.items()
                ],
            }
        context.update(
            loans=loans[:8],
            total_loans=len(loans),
            active_loans=sum(l.status == "active" for l in loans),
            total_remaining=sum((l.display_balance for l in loans), ZERO),
            total_released=sum((l.total_disbursed_amount for l in loans), ZERO),
            total_collected=(payments.aggregate(t=Sum("amount"))["t"] or ZERO)
            + (prepays.aggregate(t=Sum("amount"))["t"] or ZERO),
            total_overdue=sum((r["total_debit"] for r in due if r["is_overdue"]), ZERO),
            due_installments=due[:5],
            recent_payments=payments[:6],
            page_title="Overview",
            role=role,
            is_operations=is_operations,
            is_investor=role == "lender",
            filters=filter_values,
            branches=Branch.objects.filter(active=True),
            loan_types=Loan.LOAN_TYPE_CHOICES,
            statuses=Loan.STATUS_CHOICES,
            next_emi=due[0] if due else None,
            repayment_progress=loans[:8],
            recovery_months=recovery_months,
            pending_approvals=pending_approvals,
            pending_kyc=pending_kyc,
            branch_performance=branch_performance,
            employee_performance=employee_performance,
            investor_analytics=investor_analytics,
            approval_funnel=approval_funnel() if is_operations else None,
            principal_interest_chart=principal_interest_chart(loans),
            cash_flow_chart=cash_flow_chart(loans),
            dpd_aging=dpd_aging(loans),
            maturity_forecast=maturity_forecast(loans),
            investor_risk_return=(
                investor_risk_return(self.request.user) if role == "lender" else None
            ),
            payment_heatmap=payment_heatmap(loans),
            month_comparison=month_comparison(loans),
            role_alerts=role_alerts(self.request.user, loans, is_operations),
            saved_filters=SavedDashboardFilter.objects.filter(user=self.request.user),
            companies=(
                Company.objects.filter(active=True)
                if self.request.user.is_staff
                else []
            ),
            active_company=company_for(self.request.user),
            branch_target_url="branch_target_dashboard",
            dashboard_last_updated=timezone.now(),
        )
        return context


def _dashboard_loans(request):
    queryset = scope_loans(Loan.objects.select_related("user").all(), request.user)
    role = getattr(getattr(request.user, "profile", None), "role", "borrower")
    if request.GET.get("from_date"):
        try:
            queryset = queryset.filter(
                start_date__gte=date.fromisoformat(request.GET["from_date"])
            )
        except ValueError:
            pass
    if request.GET.get("to_date"):
        try:
            queryset = queryset.filter(
                start_date__lte=date.fromisoformat(request.GET["to_date"])
            )
        except ValueError:
            pass
    if request.GET.get("loan_type") in dict(Loan.LOAN_TYPE_CHOICES):
        queryset = queryset.filter(loan_type=request.GET["loan_type"])
    if request.GET.get("status") in dict(Loan.STATUS_CHOICES):
        queryset = queryset.filter(status=request.GET["status"])
    if request.GET.get("approval_status") in dict(LoanApproval.STATUS_CHOICES) and (
        request.user.is_staff or role in {"credit_manager", "loan_officer", "auditor"}
    ):
        queryset = queryset.filter(approval__status=request.GET["approval_status"])
    if request.GET.get("risk_grade") in {"A", "B", "C", "D"}:
        queryset = [
            loan for loan in queryset if loan.risk_grade == request.GET["risk_grade"]
        ]
    if request.GET.get("branch", "").isdigit():
        queryset = queryset.filter(user__profile__branch_id=int(request.GET["branch"]))
    return queryset


@login_required
@require_POST
def save_dashboard_filter(request):
    name = request.POST.get("name", "").strip()
    if not name:
        return JsonResponse({"error": "Filter name is required."}, status=400)
    parameters = {
        key: request.POST.get(key, "")
        for key in ("from_date", "to_date", "branch", "loan_type", "status")
    }
    saved, _ = SavedDashboardFilter.objects.update_or_create(
        user=request.user, name=name, defaults={"parameters": parameters}
    )
    return JsonResponse(
        {"id": saved.pk, "name": saved.name, "parameters": saved.parameters}
    )


@login_required
@require_POST
def delete_dashboard_filter(request, pk):
    SavedDashboardFilter.objects.filter(pk=pk, user=request.user).delete()
    return redirect("dashboard")


@login_required
@require_POST
def company_switch(request):
    if not request.user.is_staff:
        return JsonResponse({"error": "Only staff can switch companies."}, status=403)
    company_id = request.POST.get("company_id", "").strip()
    if company_id and Company.objects.filter(pk=company_id, active=True).exists():
        request.session["active_company_id"] = int(company_id)
    elif not company_id:
        request.session.pop("active_company_id", None)
    else:
        return JsonResponse({"error": "Company not found."}, status=404)
    return redirect(request.POST.get("next") or "dashboard")


@login_required
def branch_target_dashboard(request):
    role = getattr(getattr(request.user, "profile", None), "role", "")
    if not (
        request.user.is_staff
        or role in {"credit_manager", "finance_officer", "auditor", "loan_officer"}
    ):
        return redirect("dashboard")
    company = company_for(request.user)
    branches = Branch.objects.filter(active=True)
    if company:
        branches = branches.filter(company=company)
    today = timezone.localdate()
    targets = BranchTarget.objects.filter(
        branch__in=branches, period_start__lte=today, period_end__gte=today
    ).select_related("branch", "branch__company")
    rows = []
    for target in targets:
        branch_loans = scope_loans(
            Loan.objects.filter(user__profile__branch=target.branch), request.user
        )
        disbursements = (
            LoanDisbursement.objects.filter(
                loan__in=branch_loans,
                disbursement_date__range=(target.period_start, target.period_end),
                status="released",
            ).aggregate(total=Sum("amount"))["total"]
            or 0
        )
        collections = (
            Payment.objects.filter(
                loan__in=branch_loans,
                payment_date__range=(target.period_start, target.period_end),
                status="paid",
            ).aggregate(total=Sum("amount"))["total"]
            or 0
        )
        disb_pct = (
            round(float(disbursements / target.disbursement_target * 100), 2)
            if target.disbursement_target
            else 0
        )
        coll_pct = (
            round(float(collections / target.collection_target * 100), 2)
            if target.collection_target
            else 0
        )
        recovery_pct = (
            round(float(collections / disbursements * 100), 2) if disbursements else 0
        )
        employees = User.objects.filter(
            profile__branch=target.branch,
            profile__role__in={"loan_officer", "collection_officer", "finance_officer"},
        ).select_related("profile")
        employee_rows = []
        allocated = (
            target.collection_target / employees.count() if employees.exists() else 0
        )
        for employee in employees:
            assigned_loans = Loan.objects.filter(
                collection_cases__assigned_to=employee
            ).distinct()
            achieved = (
                Payment.objects.filter(
                    loan__in=assigned_loans,
                    payment_date__range=(target.period_start, target.period_end),
                    status="paid",
                ).aggregate(total=Sum("amount"))["total"]
                or 0
            )
            incentive = max(0, achieved - allocated) * target.incentive_rate / 100
            employee_rows.append(
                {
                    "name": employee.get_full_name() or employee.username,
                    "role": employee.profile.get_role_display(),
                    "achieved": achieved,
                    "target": allocated,
                    "incentive": incentive,
                }
            )
        rows.append(
            {
                "target": target,
                "disbursements": disbursements,
                "collections": collections,
                "disb_pct": disb_pct,
                "coll_pct": coll_pct,
                "recovery_pct": recovery_pct,
                "employees": employee_rows,
            }
        )
    return render(
        request,
        "dashboard/branch_targets.html",
        {
            "company": company,
            "rows": rows,
            "companies": (
                Company.objects.filter(active=True) if request.user.is_staff else []
            ),
            "active_company": company,
        },
    )


@login_required
def dashboard_export(request, export_format):
    if export_format not in {"xlsx", "excel", "pdf"}:
        return HttpResponse("Unsupported export format", status=404)
    loans = list(_dashboard_loans(request))
    role = getattr(getattr(request.user, "profile", None), "role", "borrower")
    operations = request.user.is_staff or role in {
        "credit_manager",
        "collection_officer",
        "finance_officer",
        "auditor",
        "loan_officer",
    }
    funnel = approval_funnel() if operations else None
    datasets = {
        "Principal vs interest": principal_interest_chart(loans),
        "Cash flow": cash_flow_chart(loans),
        "DPD aging": dpd_aging(loans),
        "Maturity forecast": maturity_forecast(loans),
        "Payment heatmap": payment_heatmap(loans),
    }
    if role == "lender":
        datasets["Investor risk-return"] = investor_risk_return(request.user)
    rows = [
        {
            "Loan": loan.loan_name,
            "Type": loan.get_loan_type_display(),
            "Status": loan.get_status_display(),
            "Outstanding": str(loan.current_balance),
            "EMI": str(loan.emi),
        }
        for loan in loans
    ]
    if export_format in {"xlsx", "excel"}:
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Dashboard loans"
        headers = (
            list(rows[0]) if rows else ["Loan", "Type", "Status", "Outstanding", "EMI"]
        )
        sheet.append(headers)
        for row in rows:
            sheet.append([row[h] for h in headers])
        summary = workbook.create_sheet("Dashboard summary")
        summary.append(["Metric", "Value"])
        summary.append(["Loan count", len(loans)])
        summary.append(
            [
                "Outstanding principal",
                str(sum((loan.current_balance for loan in loans), 0)),
            ]
        )
        if funnel:
            summary.append(
                [
                    "Submitted to approved %",
                    funnel["conversion"]["submitted_to_approved"],
                ]
            )
            summary.append(["Average approval days", funnel["average_days"]])
        for title, dataset in datasets.items():
            target = workbook.create_sheet(title[:31])
            if isinstance(dataset, dict):
                if "risk" in dataset:
                    target.append(["Risk grade", "Amount", "Expected return", "Count"])
                    for item in dataset["risk"]:
                        target.append(
                            [
                                item["grade"],
                                item["amount"],
                                item["return"],
                                item["count"],
                            ]
                        )
                    target.append([])
                    target.append(["Loan type", "Amount"])
                    for item in dataset["types"]:
                        target.append([item["label"], item["amount"]])
                else:
                    target.append(["Key", "Value"])
                    for key, value in dataset.items():
                        target.append([key, str(value)])
            elif dataset:
                target.append(list(dataset[0].keys()))
                for item in dataset:
                    target.append([str(value) for value in item.values()])
        stream = BytesIO()
        workbook.save(stream)
        stream.seek(0)
        response = HttpResponse(
            stream.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="loan-dashboard.xlsx"'
        return response
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    stream = BytesIO()
    pdf = canvas.Canvas(stream, pagesize=A4)
    pdf.setTitle("Loan dashboard")
    pdf.drawString(40, 800, "Loan Manager Dashboard")
    y = 770
    pdf.drawString(
        40,
        y,
        f"Loans: {len(loans)} | Outstanding: Rs. {sum((loan.current_balance for loan in loans), 0)}",
    )
    y -= 20
    if funnel:
        pdf.drawString(
            40,
            y,
            f"Approval conversion: {funnel['conversion']['submitted_to_approved']}% | Average days: {funnel['average_days']}",
        )
        y -= 20
    for title, dataset in datasets.items():
        pdf.drawString(40, y, title)
        y -= 16
        values = (
            dataset.get("risk", [])
            if isinstance(dataset, dict) and "risk" in dataset
            else dataset
        )
        for item in values[:8]:
            pdf.drawString(
                55, y, " | ".join(f"{key}: {value}" for key, value in item.items())
            )
            y -= 14
            if y < 45:
                pdf.showPage()
                y = 800
        y -= 8
        if y < 45:
            pdf.showPage()
            y = 800
    for row in rows[:35]:
        pdf.drawString(
            40,
            y,
            f"{row['Loan']} | {row['Status']} | Outstanding: Rs. {row['Outstanding']}",
        )
        y -= 18
        if y < 45:
            pdf.showPage()
            y = 800
    pdf.save()
    stream.seek(0)
    response = HttpResponse(stream.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="loan-dashboard.pdf"'
    return response


@login_required
def dashboard_refresh(request):
    loans = list(_dashboard_loans(request))
    return JsonResponse(
        {
            "last_updated": timezone.now().isoformat(),
            "loan_count": len(loans),
            "overdue": sum(
                1
                for loan in loans
                for row in __import__(
                    "loans.accounting", fromlist=["schedule"]
                ).schedule(loan)
                if row["is_overdue"]
            ),
        }
    )


@login_required
def collection_calendar(request):
    loans = list(_dashboard_loans(request))
    items = []
    for loan in loans:
        case = getattr(loan, "collection_case", None)
        if case and case.next_action_date:
            items.append(
                {
                    "date": case.next_action_date,
                    "title": loan.loan_name,
                    "kind": "Follow-up",
                    "url": f"/loans/{loan.pk}/",
                }
            )
        for row in __import__("loans.accounting", fromlist=["schedule"]).schedule(loan):
            if not row["is_paid"] and row["due_date"] >= timezone.localdate():
                items.append(
                    {
                        "date": row["due_date"],
                        "title": loan.loan_name,
                        "kind": "EMI",
                        "url": f"/loans/{loan.pk}/",
                    }
                )
    items.sort(key=lambda item: item["date"])
    return render(
        request,
        "dashboard/collection_calendar.html",
        {"items": items[:100], "page_title": "Collection calendar"},
    )


class AdminUsersView(LoginRequiredMixin, ListView):
    template_name = "dashboard/admin_users.html"
    context_object_name = "users"
    paginate_by = 15

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_staff:
            from django.shortcuts import redirect

            return redirect("dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = (
            User.objects.filter(is_staff=False)
            .select_related("profile")
            .annotate(
                total_loans=Count("loans", distinct=True),
                total_loan_amount=Coalesce(
                    Sum("loans__amount"), 0, output_field=DecimalField()
                ),
            )
            .order_by("-date_joined")
        )
        search = self.request.GET.get("q", "").strip()
        role = self.request.GET.get("role", "").strip()
        status = self.request.GET.get("status", "").strip()
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(email__icontains=search)
                | Q(profile__phone__icontains=search)
            )
        if role:
            queryset = queryset.filter(profile__role=role)
        if status == "active":
            queryset = queryset.filter(is_active=True)
        elif status == "inactive":
            queryset = queryset.filter(is_active=False)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        users = User.objects.filter(is_staff=False)
        context["total_users"] = users.count()
        context["active_users"] = users.filter(is_active=True).count()
        context["inactive_users"] = users.filter(is_active=False).count()
        context["search_query"] = self.request.GET.get("q", "")
        context["role_filter"] = self.request.GET.get("role", "")
        context["status_filter"] = self.request.GET.get("status", "")
        return context
