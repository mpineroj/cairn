import os
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from screening.models import Workspace


class Command(BaseCommand):
    help = "Create the local owner with a random password saved in a private local file. Never resets an existing account."

    def handle(self, *args, **options):
        User = get_user_model()
        if User.objects.filter(username="owner").exists():
            self.stdout.write("Owner already exists; credentials were not changed.")
            return
        path = settings.LOCAL_DIR / "dev-owner-credentials.txt"
        password = secrets.token_urlsafe(24)
        try:
            # Exclusive creation protects any existing credential record.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise CommandError(f"Credential file already exists: {path}. Inspect it before creating an owner.") from exc
        try:
            with os.fdopen(fd, "w") as file:
                file.write(f"Username: owner\nPassword: {password}\n")
            with transaction.atomic():
                owner = User.objects.create_user(username="owner", password=password)
                Workspace.objects.create(owner=owner)
        except Exception:
            path.unlink()
            raise
        self.stdout.write(f"Created owner and blank workspace. Credentials saved to {path}")
