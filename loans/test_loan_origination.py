from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from loans.models import (
    DisbursementChecklistItem,
    DisbursementTranche,
    Loan,
    LoanApplication,
    LoanDisbursement,
    SanctionVersion,
)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class LoanOriginationTests(TestCase):
    def setUp(self):
        self.borrower = User.objects.create_user("orig-borrower", password="pass")
        self.staff = User.objects.create_user(
            "orig-staff", password="pass", is_staff=True
        )

    def post(self, url, data):
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        return response

    def test_application_to_release_and_reversal(self):
        self.client.force_login(self.borrower)
        created = self.client.get("/applications/new/")
        self.assertEqual(created.status_code, 200)
        application = LoanApplication.objects.get(applicant=self.borrower)
        self.post(
            f"/applications/{application.pk}/",
            {
                "action": "save_details",
                "loan_name": "Home application",
                "loan_type": "home",
                "requested_amount": "500000",
                "tenure_years": "5",
                "interest_rate": "10",
                "monthly_income": "100000",
                "monthly_expenses": "20000",
                "existing_obligations": "5000",
                "property_value": "800000",
                "applicant_age": "30",
                "credit_score": "760",
                "source": "referral",
                "referral_name": "Agent A",
            },
        )
        self.post(
            f"/applications/{application.pk}/",
            {
                "action": "add_party",
                "party_type": "co_applicant",
                "name": "Co Applicant",
                "monthly_income": "30000",
            },
        )
        self.post(f"/applications/{application.pk}/", {"action": "submit"})
        self.client.force_login(self.staff)
        appraisal = self.post(
            f"/applications/{application.pk}/",
            {"action": "appraise", "analyst_comments": "Pass"},
        )
        self.assertEqual(appraisal.status_code, 302)
        self.post(
            f"/applications/{application.pk}/",
            {
                "action": "sanction",
                "sanctioned_amount": "400000",
                "sanction_rate": "10",
                "sanction_tenure": "5",
                "conditions": "Standard",
            },
        )
        sanction = SanctionVersion.objects.get(application=application)
        self.post(
            f"/applications/{application.pk}/",
            {"action": "approve_sanction", "sanction_id": sanction.pk},
        )
        self.post(
            f"/applications/{application.pk}/",
            {
                "action": "add_tranche",
                "sanction_id": sanction.pk,
                "amount": "100000",
                "planned_date": date.today(),
                "purpose": "Builder",
            },
        )
        tranche = DisbursementTranche.objects.get(sanction=sanction)
        self.post(
            f"/applications/{application.pk}/",
            {"action": "submit_tranche", "tranche_id": tranche.pk},
        )
        self.post(
            f"/applications/{application.pk}/",
            {"action": "approve_tranche", "tranche_id": tranche.pk},
        )
        for item in DisbursementChecklistItem.objects.filter(sanction=sanction):
            self.post(
                f"/applications/{application.pk}/",
                {
                    "action": "disbursement_checklist",
                    "item_id": item.pk,
                    "status": "verified",
                },
            )
        self.post(
            f"/applications/{application.pk}/",
            {"action": "release_tranche", "tranche_id": tranche.pk},
        )
        tranche.refresh_from_db()
        application.refresh_from_db()
        self.assertEqual(tranche.status, "released")
        self.assertEqual(application.status, "converted")
        self.assertEqual(
            LoanDisbursement.objects.filter(
                loan=application.converted_loan, status="released"
            ).count(),
            1,
        )
        self.post(
            f"/applications/{application.pk}/",
            {
                "action": "reverse_tranche",
                "tranche_id": tranche.pk,
                "reversal_reason": "Release cancelled",
            },
        )
        tranche.refresh_from_db()
        self.assertEqual(tranche.status, "reversed")
        self.assertEqual(
            LoanDisbursement.objects.filter(
                loan=application.converted_loan, status="released"
            ).count(),
            0,
        )

    def test_borrower_cannot_access_another_application(self):
        other = User.objects.create_user("other-borrower", password="pass")
        application = LoanApplication.objects.create(
            applicant=other, requested_amount=1000
        )
        self.client.force_login(self.borrower)
        self.assertEqual(
            self.client.get(f"/applications/{application.pk}/").status_code, 404
        )
