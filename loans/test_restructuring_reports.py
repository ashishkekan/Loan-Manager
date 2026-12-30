from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from loans.advanced_reports import (
    portfolio_vintage,
    profitability_report,
    roll_rate_analysis,
    writeoff_report,
    yield_report,
)
from loans.models import Loan, LoanDisbursement, LoanRestructureRequest, WriteOffRecord
from loans.restructuring import (
    apply_restructure,
    create_restructure_request,
    review_restructure,
)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RestructuringAndAdvancedReportTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.staff = User.objects.create_user(
            "restructure-admin", password="pass", is_staff=True
        )
        self.borrower = User.objects.create_user(
            "restructure-borrower", password="pass"
        )
        self.loan = Loan.objects.create(
            user=self.borrower,
            loan_name="Restructure loan",
            amount=12000,
            interest_rate=12,
            tenure_years=1,
            emi=1100,
            start_date=today - timedelta(days=40),
            first_emi_date=today - timedelta(days=10),
        )
        LoanDisbursement.objects.create(
            loan=self.loan,
            amount=12000,
            disbursement_date=self.loan.start_date,
        )

    def test_restructure_approval_apply_and_moratorium_change_schedule(self):
        item = create_restructure_request(
            loan=self.loan,
            actor=self.staff,
            request_type="combined",
            effective_date=timezone.localdate(),
            reason="Temporary income disruption",
            new_emi=Decimal("900"),
            new_tenure_years=2,
            moratorium_periods=2,
            new_interest_rate=Decimal("10.5"),
        )
        self.assertEqual(item.status, "submitted")
        review_restructure(
            item, actor=self.staff, action="approve", comments="Approved by credit"
        )
        item.refresh_from_db()
        self.assertEqual(item.status, "approved")
        apply_restructure(item, actor=self.staff)
        item.refresh_from_db()
        self.loan.refresh_from_db()
        self.assertEqual(item.status, "applied")
        self.assertEqual(self.loan.emi, Decimal("900.00"))
        self.assertEqual(self.loan.tenure_years, 2)
        self.assertEqual(self.loan.restructure_version, 1)
        self.assertEqual(self.loan.rate_revisions.count(), 1)
        self.assertTrue(self.loan.restructure_anchor_date)

    def test_restructure_routes_and_advanced_report_exports(self):
        self.client.force_login(self.staff)
        self.assertEqual(
            self.client.get(f"/loans/{self.loan.pk}/restructure/").status_code, 200
        )
        self.assertEqual(
            self.client.get("/reports/advanced/?report=vintage").status_code, 200
        )
        export = self.client.get("/reports/advanced/vintage/excel/")
        self.assertEqual(export.status_code, 200)
        self.assertIn("spreadsheet", export["Content-Type"])

    def test_advanced_report_calculations_and_writeoff(self):
        filters = {
            "from_date_obj": None,
            "to_date_obj": None,
            "loan_type": "",
            "status": "",
            "user_id": "",
        }
        self.assertEqual(portfolio_vintage(filters)[0]["loans"], 1)
        self.assertEqual(len(roll_rate_analysis(filters)), 1)
        self.assertEqual(yield_report(filters)[0]["loan"], self.loan.loan_name)
        self.assertEqual(profitability_report(filters)[0]["loan"], self.loan.loan_name)
        WriteOffRecord.objects.create(
            loan=self.loan,
            amount=Decimal("100"),
            write_off_date=timezone.localdate(),
            reason="Approved hardship",
            status="approved",
            approved_by=self.staff,
        )
        self.assertEqual(writeoff_report(filters)[0]["amount"], Decimal("100"))
