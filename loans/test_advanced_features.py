from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import KYCDocument
from loans.models import (
    ApprovalChecklistItem,
    CollectionCase,
    LateFeeRule,
    Loan,
    LoanDisbursement,
    LoanApproval,
)
from loans.services.advanced import (
    calculate_late_charge,
    get_or_create_collection_case,
    transition_approval,
)
from payments.models import PartialPayment
from payments.services import process_partial_payment
from payments.services import process_emi_payment


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AdvancedLoanFeatureTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("advanced-borrower", password="pass")
        self.staff = User.objects.create_user(
            "advanced-staff", password="pass", is_staff=True
        )
        self.reviewer = User.objects.create_user(
            "advanced-reviewer", password="pass", is_staff=True
        )
        self.approver = User.objects.create_user(
            "advanced-approver", password="pass", is_staff=True
        )
        today = timezone.localdate()
        self.loan = Loan.objects.create(
            user=self.user,
            loan_name="Advanced loan",
            amount=1000,
            interest_rate=0,
            tenure_years=1,
            emi=600,
            start_date=today - timedelta(days=70),
            first_emi_date=today - timedelta(days=60),
        )
        LoanDisbursement.objects.create(
            loan=self.loan, amount=1000, disbursement_date=self.loan.start_date
        )

    def test_late_fee_and_collection_bucket(self):
        rule = LateFeeRule.objects.create(
            name="Standard",
            grace_days=5,
            fee_type="fixed",
            fee_value=50,
            penal_interest_rate=10,
        )
        charge = calculate_late_charge(
            self.loan,
            timezone.localdate() - timedelta(days=10),
            as_of=timezone.localdate(),
            rule=rule,
        )
        self.assertEqual(charge["fee"], Decimal("50.00"))
        case = get_or_create_collection_case(self.loan)
        self.assertIsInstance(case, CollectionCase)

    def test_multilevel_approval_and_history(self):
        approval = LoanApproval.objects.create(loan=self.loan, required_levels=2)
        transition_approval(self.loan, self.staff, "submitted")
        transition_approval(self.loan, self.reviewer, "under_review")
        ApprovalChecklistItem.objects.filter(approval=approval).update(
            status="verified"
        )
        transition_approval(self.loan, self.approver, "approved")
        approval.refresh_from_db()
        self.assertEqual(approval.status, "under_review")
        self.assertEqual(approval.current_level, 2)

    def test_partial_payment_is_idempotent_and_allocated(self):
        partial = process_partial_payment(
            self.loan,
            Decimal("100"),
            timezone.localdate(),
            request_key="partial-test",
            expected_period=1,
        )
        self.assertEqual(partial.amount, Decimal("100.00"))
        self.assertEqual(
            PartialPayment.objects.filter(request_key="partial-test").count(), 1
        )
        self.assertEqual(
            process_partial_payment(
                self.loan,
                Decimal("100"),
                timezone.localdate(),
                request_key="partial-test",
                expected_period=1,
            ).pk,
            partial.pk,
        )

    def test_kyc_document_starts_pending(self):
        document = KYCDocument.objects.create(
            user=self.user,
            doc_type="pan",
            title="PAN",
            document_number="ABCDE1234F",
            file=SimpleUploadedFile("pan.txt", b"test"),
        )
        self.assertEqual(document.status, "pending")
        self.assertEqual(document.masked_number, "******234F")

    def test_late_fee_is_recorded_on_confirmed_emi(self):
        LateFeeRule.objects.create(
            name="Late", grace_days=0, fee_type="fixed", fee_value=25
        )
        payment = process_emi_payment(
            self.loan,
            request_key="late-emi",
            expected_period=1,
            expected_amount=Decimal("625"),
        )
        self.assertEqual(payment.late_fee_component, Decimal("25.00"))
        self.assertEqual(payment.amount, Decimal("625.00"))
