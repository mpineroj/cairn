import getpass
import sys
from django.core.management.base import BaseCommand, CommandError
from screening.credentials import save_openai_key


class Command(BaseCommand):
    help = "Prompt privately for the local worker's OpenAI key. Never prints the key."

    def handle(self, *args, **options):
        if not sys.stdin.isatty():
            raise CommandError("Run make openai-key in an interactive terminal so the key can be entered without echoing.")
        key = getpass.getpass("OpenAI API key (hidden): ").strip()
        try:
            save_openai_key(key)
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write("Saved the worker key locally with owner-only file permissions. No API call was made.")
