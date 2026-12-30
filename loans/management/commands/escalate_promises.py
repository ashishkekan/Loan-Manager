from django.core.management.base import BaseCommand
from django.utils import timezone
from loans.models import CollectionActivity, CollectionCase


class Command(BaseCommand):
    help = (
        "Escalate collection promises that were not completed by their promised date."
    )

    def handle(self, *args, **options):
        today = timezone.localdate()
        cases = CollectionCase.objects.filter(
            status="promise_to_pay", promise_to_pay_date__lt=today
        )
        count = 0
        for case in cases:
            case.status = "open"
            case.escalation_level += 1
            case.next_action_date = today
            case.save(update_fields=["status", "escalation_level", "next_action_date"])
            CollectionActivity.objects.create(
                case=case,
                actor=case.assigned_to or case.loan.user,
                activity_type="promise_failed",
                remarks="Promise-to-pay date passed without resolution.",
            )
            count += 1
        self.stdout.write(self.style.SUCCESS(f"Escalated {count} failed promises."))
