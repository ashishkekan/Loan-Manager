from django.urls import path

from loans.portal_views import (
    closure_certificate,
    interest_certificate,
    outstanding_certificate,
    repayment_certificate,
)
from loans.portal_views import investor_statement, sanction_letter
from loans.advanced_report_views import investor_tax_statement_view

urlpatterns = [
    path(
        "loans/<int:loan_id>/repayment-certificate/",
        repayment_certificate,
        name="repayment_certificate",
    ),
    path(
        "loans/<int:loan_id>/interest-certificate/",
        interest_certificate,
        name="interest_certificate",
    ),
    path(
        "loans/<int:loan_id>/outstanding-certificate/",
        outstanding_certificate,
        name="outstanding_certificate",
    ),
    path(
        "loans/<int:loan_id>/closure-certificate/",
        closure_certificate,
        name="closure_certificate",
    ),
    path(
        "loans/<int:loan_id>/sanction-letter/", sanction_letter, name="sanction_letter"
    ),
    path("investor/statement/", investor_statement, name="investor_statement"),
    path(
        "investor/tax-statement/",
        investor_tax_statement_view,
        name="investor_tax_statement",
    ),
]
