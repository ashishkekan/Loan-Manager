from django.core.management.base import BaseCommand
from loans.models import CollectionCase, CollectionStrategy, Loan
from loans.services.advanced import get_or_create_collection_case


class Command(BaseCommand):
    help = "Update DPD buckets, default status, escalation and applicable collection strategy."

    def handle(self, *args, **options):
        updated = 0
        for loan in Loan.objects.filter(status__in=["active", "default"]):
            case = get_or_create_collection_case(loan)
            strategy = (
                CollectionStrategy.objects.filter(active=True)
                .filter(dpd_bucket=case.dpd_bucket)
                .filter(risk_grade__in=["", loan.risk_grade])
                .order_by("-risk_grade")
                .first()
            )
            if strategy:
                case.escalation_level = max(
                    case.escalation_level, strategy.escalation_level
                )
                case.save(update_fields=["escalation_level"])
            updated += 1
        self.stdout.write(
            self.style.SUCCESS(f"Synchronized {updated} collection cases.")
        )
