import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from screening.models import InteractionEvent, LLMCall, RequestLog


class Command(BaseCommand):
    help = "Write the append-only study log (provider calls and saved requests) as JSON Lines files."

    def add_arguments(self, parser):
        parser.add_argument("out", help="Directory to create; it must not exist yet.")
        parser.add_argument("--username", help="Export only this participant's rows.")

    def handle(self, *args, **options):
        out = Path(options["out"])
        if out.exists():
            raise CommandError(f"{out} already exists; choose a new directory so earlier exports are never overwritten.")
        users = dict(get_user_model().objects.values_list("pk", "username"))
        calls, requests, events = LLMCall.objects.all(), RequestLog.objects.all(), InteractionEvent.objects.all()
        if options["username"]:
            user_id = next((pk for pk, name in users.items() if name == options["username"]), None)
            if user_id is None:
                raise CommandError(f"No user named {options['username']}.")
            calls, requests, events = calls.filter(user_id=user_id), requests.filter(user_id=user_id), events.filter(user_id=user_id)
        out.mkdir(parents=True)
        counts = {}
        for name, rows in (("llm_calls", calls), ("requests", requests), ("interaction_events", events)):
            with (out / f"{name}.jsonl").open("w", encoding="utf-8") as file:
                counts[name] = 0
                for row in rows.order_by(rows.model._meta.ordering[0], "id").iterator():
                    record = {"id": row.pk, **{f.name: getattr(row, f.name) for f in row._meta.fields if f.name != "id"}}
                    record["username"] = users.get(row.user_id)
                    file.write(json.dumps(record, cls=DjangoJSONEncoder, ensure_ascii=False) + "\n")
                    counts[name] += 1
        versions = {v for rows in (calls, requests, events) for v in rows.values_list("app_version", flat=True)}
        manifest = {"exported_at": timezone.now(), "username": options["username"], "counts": counts, "app_versions": sorted(versions)}
        (out / "manifest.json").write_text(json.dumps(manifest, cls=DjangoJSONEncoder, indent=2) + "\n", encoding="utf-8")
        self.stdout.write(f"Wrote {counts['llm_calls']} provider calls, {counts['requests']} requests, and "
                          f"{counts['interaction_events']} interaction events to {out}.")
