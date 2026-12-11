from django.core.management.base import BaseCommand, CommandError
from screening.imports import import_elicit


class Command(BaseCommand):
    help = "Import an Elicit CSV of study records into the evidence workspace."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **options):
        try:
            result = import_elicit(options["path"])
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(str(result))
