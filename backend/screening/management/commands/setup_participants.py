import os
import re
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from screening.seeds import load_pack, seed_participant

CODE = re.compile(r"[A-Za-z0-9_-]{1,40}")


class Command(BaseCommand):
    help = ("Create study participant accounts, each with its own copy of a seed pack. Access codes are appended to a "
            "private local file and never printed. Existing accounts are never changed.")

    def add_arguments(self, parser):
        parser.add_argument("codes", nargs="+", help="Participant codes, such as P01 P02. Use codes, not names.")
        parser.add_argument("--seed", required=True, help="Path to a seed pack directory containing seed.json.")

    def handle(self, *args, codes, seed, **options):
        if len(set(codes)) != len(codes) or not all(CODE.fullmatch(code) for code in codes):
            raise CommandError("Codes must be distinct and use 1–40 letters, digits, dashes, or underscores.")
        if "owner" in {code.lower() for code in codes}:
            raise CommandError("'owner' is reserved for the local owner account.")
        User = get_user_model()
        existing = sorted(User.objects.filter(username__in=codes).values_list("username", flat=True))
        if existing:
            raise CommandError(f"Already exists, nothing created: {', '.join(existing)}.")
        try:
            pack = load_pack(seed)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        path = settings.LOCAL_DIR / "participant-credentials.txt"
        created = timezone.now().isoformat(timespec="seconds")
        lines = []
        with transaction.atomic():
            for code in codes:
                password = secrets.token_urlsafe(9)
                seed_participant(User.objects.create_user(username=code, password=password), pack)
                lines.append(f"{code}\t{password}\t{pack['version']}\t{created}\n")
            # Write inside the transaction: if the file cannot be saved, no account is created without its code.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            empty = os.fstat(fd).st_size == 0
            with os.fdopen(fd, "a") as file:
                if empty:
                    file.write("code\taccess_code\tseed_version\tcreated_at\n")
                file.writelines(lines)
        sizes = ", ".join(f"{w['kind']}: {len(w['sources'])} sources, {len(w['criteria'])} criteria" for w in pack["workspaces"])
        self.stdout.write(f"Created {len(codes)} participant(s) from seed {pack['version']} ({sizes}). "
                          f"Access codes appended to {path}")
