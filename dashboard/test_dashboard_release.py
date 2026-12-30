from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from io import BytesIO
from openpyxl import Workbook
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Branch, BranchTarget, Company, KYCDocument
from loans.models import (
    BankTransaction,
    JournalEntry,
    JournalLine,
    Loan,
    LoanApproval,
    LoanDisbursement,
    TaxEntry,
)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class DashboardReleaseTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.borrower = User.objects.create_user("dash-borrower", password="pass")
        self.staff = User.objects.create_user(
            "dash-staff", password="pass", is_staff=True
        )
        self.branch = Branch.objects.create(name="Central", code="CTR")
        self.borrower.profile.branch = self.branch
        self.borrower.profile.save(update_fields=["branch"])
        self.loan = Loan.objects.create(
            user=self.borrower,
            loan_name="Dashboard loan",
            amount=1000,
            interest_rate=0,
            tenure_years=1,
            emi=600,
            start_date=today - timedelta(days=60),
            first_emi_date=today - timedelta(days=30),
        )
        LoanDisbursement.objects.create(
            loan=self.loan, amount=1000, disbursement_date=self.loan.start_date
        )
        LoanApproval.objects.create(loan=self.loan, status="submitted")
        KYCDocument.objects.create(
            user=self.borrower,
            doc_type="pan",
            title="PAN",
            file="kyc_documents/pan.txt",
            status="pending",
        )

    def test_borrower_dashboard_is_scoped_and_has_countdown_progress(self):
        self.client.force_login(self.borrower)
        response = self.client.get("/dashboard/?loan_type=home&status=active")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["is_operations"])
        self.assertEqual(len(response.context["repayment_progress"]), 1)
        self.assertEqual(len(response.context["recovery_months"]), 6)

    def test_operations_dashboard_has_pending_work_and_branch_filter(self):
        self.client.force_login(self.staff)
        response = self.client.get(f"/dashboard/?branch={self.branch.pk}&status=active")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_operations"])
        self.assertEqual(response.context["pending_approvals"], 1)
        self.assertEqual(response.context["pending_kyc"], 1)
        self.assertEqual(response.context["branch_performance"][0]["name"], "Central")

    def test_investor_dashboard_context(self):
        investor = User.objects.create_user("dash-investor", password="pass")
        investor.profile.role = "lender"
        investor.profile.save(update_fields=["role"])
        self.client.force_login(investor)
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_investor"])
        self.assertEqual(response.context["investor_analytics"]["count"], 0)

    def test_dashboard_tools_save_filter_refresh_and_exports(self):
        self.client.force_login(self.staff)
        saved = self.client.post(
            "/dashboard/filters/save/",
            {"name": "Active home", "status": "active", "loan_type": "home"},
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["name"], "Active home")
        self.assertEqual(self.client.get("/dashboard/refresh/").status_code, 200)
        self.assertEqual(
            self.client.get("/dashboard/collection-calendar/").status_code, 200
        )
        self.assertEqual(self.client.get("/dashboard/export/xlsx/").status_code, 200)
        self.assertEqual(self.client.get("/dashboard/export/pdf/").status_code, 200)

    def test_staff_can_switch_company_and_open_branch_target_dashboard(self):
        company = Company.objects.create(name="North Finance", code="NORTH")
        self.branch.company = company
        self.branch.save(update_fields=["company"])
        self.borrower.profile.company = company
        self.borrower.profile.save(update_fields=["company"])
        BranchTarget.objects.create(
            branch=self.branch,
            period_start=timezone.localdate().replace(day=1),
            period_end=timezone.localdate() + timedelta(days=30),
            disbursement_target=1000,
            collection_target=500,
            recovery_target=50,
            incentive_rate=2,
        )
        self.client.force_login(self.staff)
        switched = self.client.post(
            "/dashboard/company-switch/",
            {"company_id": company.pk, "next": "dashboard"},
        )
        self.assertRedirects(switched, "/dashboard/")
        dashboard = self.client.get("/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.context["active_company"], company)
        target_page = self.client.get("/dashboard/branch-targets/")
        self.assertEqual(target_page.status_code, 200)
        self.assertEqual(len(target_page.context["rows"]), 1)

    def test_accounting_journal_tax_and_bank_reconciliation(self):
        company = Company.objects.create(name="Finance Co", code="FIN")
        self.client.force_login(self.staff)
        self.client.post(
            "/dashboard/company-switch/",
            {"company_id": company.pk, "next": "accounting_dashboard"},
        )
        page = self.client.get("/accounting/")
        self.assertEqual(page.status_code, 200)
        accounts = list(page.context["accounts"])
        debit = next(item for item in accounts if item.code == "1100")
        credit = next(item for item in accounts if item.code == "4000")
        posted = self.client.post(
            "/accounting/journal/create/",
            {
                "entry_date": timezone.localdate(),
                "description": "Interest accrual",
                "debit_account": debit.pk,
                "credit_account": credit.pk,
                "amount": "125.50",
            },
        )
        self.assertRedirects(posted, "/accounting/")
        entry = JournalEntry.objects.get(company=company)
        self.assertEqual(
            entry.lines.aggregate(debit=Sum("debit"))["debit"], Decimal("125.50")
        )
        bank = self.client.post(
            "/accounting/bank/create/",
            {
                "transaction_date": timezone.localdate(),
                "description": "Bank receipt",
                "amount": "125.50",
                "direction": "credit",
            },
        )
        self.assertEqual(bank.status_code, 302)
        transaction = BankTransaction.objects.get(company=company)
        line = JournalLine.objects.filter(entry=entry, credit__gt=0).first()
        matched = self.client.post(
            f"/accounting/bank/{transaction.pk}/match/", {"journal_line_id": line.pk}
        )
        self.assertEqual(matched.status_code, 302)
        self.assertEqual(
            BankTransaction.objects.get(pk=transaction.pk).status, "matched"
        )
        tax = self.client.post(
            "/accounting/tax/create/",
            {
                "tax_date": timezone.localdate(),
                "tax_type": "gst",
                "taxable_amount": "1000",
                "tax_amount": "180",
                "reference": "GST-1",
            },
        )
        self.assertEqual(tax.status_code, 302)
        self.assertEqual(
            TaxEntry.objects.filter(company=company, tax_type="gst").count(), 1
        )
        self.assertEqual(
            self.client.get("/accounting/incentives/export/").status_code, 200
        )

    def test_csv_and_xlsx_statement_import_is_idempotent_and_suggests_match(self):
        company = Company.objects.create(name="Statement Co", code="STMT")
        self.client.force_login(self.staff)
        self.client.post(
            "/dashboard/company-switch/",
            {"company_id": company.pk, "next": "accounting_dashboard"},
        )
        page = self.client.get("/accounting/")
        accounts = list(page.context["accounts"])
        debit = next(item for item in accounts if item.code == "1100")
        credit = next(item for item in accounts if item.code == "4000")
        self.client.post(
            "/accounting/journal/create/",
            {
                "entry_date": timezone.localdate(),
                "reference": "UTR-100",
                "description": "Interest receipt",
                "debit_account": debit.pk,
                "credit_account": credit.pk,
                "amount": "250.00",
            },
        )
        csv_file = SimpleUploadedFile(
            "statement.csv",
            f"Date,Reference,Description,Amount\n{timezone.localdate()},UTR-100,Interest receipt,250.00\n".encode(),
            content_type="text/csv",
        )
        imported = self.client.post("/accounting/bank/import/", {"statement": csv_file})
        self.assertEqual(imported.status_code, 302)
        item = BankTransaction.objects.get(company=company)
        self.assertIsNotNone(item.suggested_line)
        self.assertGreaterEqual(item.suggestion_score, 80)
        duplicate = SimpleUploadedFile(
            "statement.csv",
            f"Date,Reference,Description,Amount\n{timezone.localdate()},UTR-100,Interest receipt,250.00\n".encode(),
            content_type="text/csv",
        )
        self.client.post("/accounting/bank/import/", {"statement": duplicate})
        self.assertEqual(BankTransaction.objects.filter(company=company).count(), 1)
        matched = self.client.post(
            f"/accounting/bank/{item.pk}/match/",
            {"journal_line_id": item.suggested_line_id},
        )
        self.assertEqual(matched.status_code, 302)
        self.assertEqual(BankTransaction.objects.get(pk=item.pk).status, "matched")
        workbook = Workbook()
        workbook.active.append(["Date", "Reference", "Narration", "Debit"])
        workbook.active.append([timezone.localdate(), "UTR-200", "Another debit", 50])
        stream = BytesIO()
        workbook.save(stream)
        excel_file = SimpleUploadedFile(
            "statement.xlsx",
            stream.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.post("/accounting/bank/import/", {"statement": excel_file})
        self.assertEqual(BankTransaction.objects.filter(company=company).count(), 2)
