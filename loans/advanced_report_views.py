import csv
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render

from loans.access import can_access
from loans.advanced_reports import REPORTS
from loans.reports import get_report_filters


def _report_rows(report_key, filters, user=None):
    _, generator = REPORTS[report_key]
    return generator(filters) if user is None else generator(filters, user=user)


@login_required
def advanced_reports(request):
    if not can_access(request.user, "reports"):
        messages.error(request, "You do not have permission to access Reports.")
        return redirect("dashboard")
    report_key = request.GET.get("report", "vintage")
    if report_key not in REPORTS:
        report_key = "vintage"
    filters = get_report_filters(request)
    filters["scope_user"] = request.user
    rows = _report_rows(report_key, filters)
    return render(
        request,
        "loans/advanced_reports.html",
        {
            "reports": REPORTS,
            "active_report": report_key,
            "filters": filters,
            "rows": rows,
            "report_title": REPORTS[report_key][0],
        },
    )


def _export_rows(report_key, rows, fmt):
    title = REPORTS[report_key][0]
    safe = report_key.replace("_", "-")
    if fmt == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{safe}-report.csv"'
        if rows:
            writer = csv.DictWriter(response, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        return response
    if fmt == "excel":
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = title[:31]
        if rows:
            sheet.append(list(rows[0].keys()))
            for row in rows:
                sheet.append([str(value) for value in row.values()])
        stream = BytesIO()
        workbook.save(stream)
        response = HttpResponse(
            stream.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{safe}-report.xlsx"'
        return response
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    stream = BytesIO()
    pdf = canvas.Canvas(stream, pagesize=A4)
    pdf.setTitle(title)
    pdf.drawString(36, 800, title)
    y = 775
    for row in rows:
        text = " | ".join(f"{key}: {value}" for key, value in row.items())
        pdf.drawString(36, y, text[:145])
        y -= 16
        if y < 40:
            pdf.showPage()
            y = 800
    pdf.save()
    response = HttpResponse(stream.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{safe}-report.pdf"'
    return response


@login_required
def export_advanced_report(request, report_key, format):
    if (
        not can_access(request.user, "reports")
        or report_key not in REPORTS
        or format not in {"excel", "csv", "pdf"}
    ):
        return redirect("dashboard")
    filters = get_report_filters(request)
    filters["scope_user"] = request.user
    return _export_rows(report_key, _report_rows(report_key, filters), format)


@login_required
def investor_tax_statement_view(request):
    if (
        getattr(getattr(request.user, "profile", None), "role", "") != "lender"
        and not request.user.is_staff
    ):
        return redirect("dashboard")
    filters = get_report_filters(request)
    filters["scope_user"] = request.user if not request.user.is_staff else None
    rows = _report_rows(
        "investor_tax",
        filters,
        user=request.user if not request.user.is_staff else None,
    )
    if request.GET.get("format") in {"excel", "csv", "pdf"}:
        return _export_rows("investor_tax", rows, request.GET["format"])
    return render(
        request,
        "loans/advanced_reports.html",
        {
            "reports": {"investor_tax": REPORTS["investor_tax"]},
            "active_report": "investor_tax",
            "filters": filters,
            "rows": rows,
            "report_title": "Investor tax statement",
            "investor_view": True,
        },
    )
