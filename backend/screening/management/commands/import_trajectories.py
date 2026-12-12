from django.core.management.base import BaseCommand, CommandError
from screening.imports import import_trajectories


class Command(BaseCommand):
    help = "Import selected agent trajectories from JSON or JSONL into the trajectory workspace."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **options):
        try:
            result = import_trajectories(options["path"])
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(str(result))
