"""Receive batched browser interaction events for the study log."""
import json
import re

from django.conf import settings
from django.http import JsonResponse
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from .models import InteractionEvent
from .study_log import _session_hash
from .views import api, body

MAX_EVENTS = 200
MAX_DATA_BYTES = 16 * 1024
EVENT_TYPE = re.compile(r"[a-z][a-z0-9_.]{0,79}")
ID = re.compile(r"[A-Za-z0-9-]{1,64}")


def _id(value, limit=36):
    return value if isinstance(value, str) and ID.fullmatch(value) and len(value) <= limit else ""


@require_POST
@api
def events(request):
    """Store valid events and skip malformed ones; a bad event never discards the rest of the batch."""
    data = body(request)
    page_id, items = data.get("page_id"), data.get("events")
    if not _id(page_id, 64) or not isinstance(items, list) or len(items) > MAX_EVENTS:
        raise ValueError(f"Send a page id and at most {MAX_EVENTS} events.")
    if not settings.STUDY_LOGGING:
        return JsonResponse({"accepted": 0, "rejected": 0, "logging": False})
    common = {"page_id": page_id, "user_id": request.user.pk, "session": _session_hash(request),
              "workspace_id": str(request.workspace.pk), "app_version": settings.APP_VERSION}
    rows, rejected = [], 0
    for item in items:
        payload = item.get("data", {}) if isinstance(item, dict) else None
        seq = item.get("seq") if isinstance(item, dict) else None
        if (not isinstance(payload, dict) or not isinstance(item.get("type"), str) or not EVENT_TYPE.fullmatch(item["type"])
                or type(seq) is not int or seq < 0 or len(json.dumps(payload)) > MAX_DATA_BYTES):
            rejected += 1
            continue
        client_at = parse_datetime(item["at"]) if isinstance(item.get("at"), str) else None
        rows.append(InteractionEvent(**common, client_at=client_at, seq=seq, type=item["type"],
                                     run_id=_id(item.get("run")), run_resume_id=_id(item.get("item")), data=payload))
    InteractionEvent.objects.bulk_create(rows)
    return JsonResponse({"accepted": len(rows), "rejected": rejected, "logging": True})
