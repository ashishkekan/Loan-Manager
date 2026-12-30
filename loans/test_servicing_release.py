from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from loans.models import (
    EMIBounce,
    Loan,
    LoanDisbursement,
    LoanClosureRequest,
    LoanRenewalRequest,
)
from payments.models import Payment


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ServicingReleaseTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("service-borrower", password="pass")
        self.staff = User.objects.create_user(
            "service-staff", password="pass", is_staff=True
        )
        self.loan = Loan.objects.create(
            user=self.user,
            loan_name="Service loan",
            amount=10000,
            interest_rate=0,
            tenure_years=1,
            emi=1000,
            start_date=date.today() - timedelta(days=30),
            first_emi_date=date.today() - timedelta(days=30),
        )
        LoanDisbursement.objects.create(
            loan=self.loan, amount=10000, disbursement_date=self.loan.start_date
        )
        self.payment = Payment.objects.create(
            loan=self.loan,
            payment_number=1,
            amount=1000,
            principal_component=1000,
            interest_component=0,
            balance_after=9000,
            due_date=self.loan.first_emi_date,
            payment_date=date.today(),
            status="paid",
            request_key="service-payment",
        )

    def test_bounce_and_reversal_workflow(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            f"/payments/{self.payment.pk}/bounce/",
            {"bounce_charge": "250", "retry_date": date.today()},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Payment.objects.get(pk=self.payment.pk).status, "bounced")
        self.assertEqual(EMIBounce.objects.count(), 1)
        response = self.client.post(
            f"/payments/{self.payment.pk}/reverse/", {"reason": "Bank return"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Payment.objects.get(pk=self.payment.pk).status, "reversed")

    def test_statement_closure_renewal_and_servicing_page(self):
        self.client.force_login(self.user)
        self.assertEqual(
            self.client.get(f"/loans/{self.loan.pk}/servicing/").status_code, 200
        )
        statement = self.client.get(f"/loans/{self.loan.pk}/statement.csv")
        self.assertEqual(statement.status_code, 200)
        self.assertIn(b"EMI", statement.content)
        self.assertEqual(
            self.client.post(f"/loans/{self.loan.pk}/closure-request/", {}).status_code,
            302,
        )
        self.assertEqual(
            self.client.post(
                f"/loans/{self.loan.pk}/renewal-request/", {"requested_amount": "5000"}
            ).status_code,
            302,
        )
        self.assertEqual(LoanClosureRequest.objects.count(), 1)
        self.assertEqual(LoanRenewalRequest.objects.count(), 1)
