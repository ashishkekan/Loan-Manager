from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.utils import timezone

from loans.models import InvestorPayout, Investment
from payments.models import Payment


class Command(BaseCommand):
    help = (
        "Create idempotent pro-rata investor payout records from settled loan payments."
    )

    def handle(self, *args, **options):
        created = 0
        for investment in Investment.objects.select_related("loan").filter(
            status="active"
        ):
            total_funded = investment.loan.investments.filter(
                status__in=["active", "returned"]
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
            if total_funded <= 0:
                continue
            for payment in Payment.objects.filter(loan=investment.loan, status="paid"):
                amount = (payment.amount * investment.amount / total_funded).quantize(
                    Decimal("0.01")
                )
                _, was_created = InvestorPayout.objects.get_or_create(
                    investment=investment,
                    payout_date=payment.payment_date,
                    reference=f"payment-{payment.pk}",
                    defaults={"amount": amount, "status": "scheduled"},
                )
                created += int(was_created)
        self.stdout.write(
            f"Created {created} investor payout records. No bank transfer was initiated."
        )
