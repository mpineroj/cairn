from django.core.management.base import BaseCommand, CommandError
from screening.imports import import_resumes


class Command(BaseCommand):
    help = 'Import one PDF or DOCX resume, or all supported resumes in a directory.'

    def add_arguments(self, parser):
        parser.add_argument('path')

    def handle(self, *args, **options):
        try:
            result = import_resumes(options['path'])
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(str(result))
