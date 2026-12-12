"""Refresh explanations for one revealed screening without changing its saved judgment."""
import uuid

from django.core.management.base import BaseCommand, CommandError

from screening.explanation_refresh import refresh_explanations
from screening.models import RunResume
from screening.providers.types import ProviderError


class Command(BaseCommand):
    help = "Make one billed explanation refresh for the specified revealed run-resume item."

    def add_arguments(self, parser):
        parser.add_argument("item_id", type=uuid.UUID)

    def handle(self, *args, **options):
        try:
            attempt = refresh_explanations(options["item_id"])
        except RunResume.DoesNotExist:
            raise CommandError("The saved run-resume item or its revealed judgment was not found.") from None
        except (ValueError, ProviderError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(f"Refreshed explanations for item {attempt.run_resume_id}; saved as model attempt {attempt.number}.")
