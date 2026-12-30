from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Company
from accounts.tenant import scope_loans
from loans.models import Loan, LoanDisbursement, LoanTopUpRequest, RefinanceRequest


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class NextFeatureTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.staff = User.objects.create_user(
            "next-staff", password="pass", is_staff=True
        )
        self.borrower = User.objects.create_user("next-borrower", password="pass")
        self.loan = Loan.objects.create(
            user=self.borrower,
            loan_name="Next features loan",
            amount=10000,
            interest_rate=10,
            tenure_years=1,
            emi=900,
            start_date=today - timedelta(days=30),
            first_emi_date=today,
        )
        LoanDisbursement.objects.create(
            loan=self.loan, amount=10000, disbursement_date=self.loan.start_date
        )

    def test_topup_refinance_mobile_and_pwa_routes(self):
        self.client.force_login(self.borrower)
        self.assertEqual(
            self.client.get(f"/loans/{self.loan.pk}/topup/").status_code, 200
        )
        self.assertEqual(
            self.client.post(
                f"/loans/{self.loan.pk}/topup/",
                {
                    "requested_amount": "1000",
                    "purpose": "Business",
                    "reason": "Working capital",
                },
            ).status_code,
            302,
        )
        self.assertEqual(LoanTopUpRequest.objects.count(), 1)
        self.assertEqual(
            self.client.get(f"/loans/{self.loan.pk}/refinance/").status_code, 200
        )
        self.assertEqual(self.client.get("/mobile/").status_code, 200)
        self.assertEqual(self.client.get("/manifest.webmanifest").status_code, 200)
        self.assertEqual(self.client.get("/sw.js").status_code, 200)

    def test_staff_can_review_topup_and_create_legal_recovery_case(self):
        item = LoanTopUpRequest.objects.create(
            loan=self.loan,
            requested_by=self.borrower,
            requested_amount=Decimal("1000"),
            purpose="Working capital",
        )
        self.client.force_login(self.staff)
        response = self.client.post(
            f"/topup/{item.pk}/review/",
            {"action": "approve", "approved_amount": "1000"},
        )
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "approved")
        self.assertEqual(
            self.client.post(
                f"/loans/{self.loan.pk}/legal-case/",
                {
                    "notice_type": "Demand notice",
                    "notice_date": str(timezone.localdate()),
                    "notes": "Follow-up",
                },
            ).status_code,
            302,
        )
        self.assertEqual(self.client.get("/legal-recovery/").status_code, 200)

    def test_company_scope_keeps_operations_data_isolated(self):
        company_a = Company.objects.create(name="Alpha Finance", code="ALPHA")
        company_b = Company.objects.create(name="Beta Finance", code="BETA")
        self.borrower.profile.company = company_a
        self.borrower.profile.save(update_fields=["company"])
        other = User.objects.create_user("other-borrower", password="pass")
        other.profile.company = company_b
        other.profile.save(update_fields=["company"])
        other_loan = Loan.objects.create(
            user=other,
            loan_name="Other loan",
            amount=1000,
            interest_rate=10,
            tenure_years=1,
            emi=100,
            start_date=timezone.localdate(),
        )
        self.staff.profile.company = company_a
        self.staff.profile.role = "credit_manager"
        self.staff.profile.save(update_fields=["company", "role"])
        scoped = scope_loans(Loan.objects.all(), self.staff)
        self.assertIn(self.loan, scoped)
        self.assertNotIn(other_loan, scoped)
