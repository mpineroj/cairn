"""Public sandbox entry, isolated imports, and durable request budgets."""
import hashlib
import json
import uuid
from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import PublicCounter, Resume, Workspace
from .providers.types import ProviderError
from .seeds import load_pack, seed_participant
from .study_log import current
from .views import api, session_data


class LimitReached(Exception):
    pass


@transaction.atomic
def consume(limits):
    """Reserve every applicable allowance, or roll back the entire reservation.

    A rejected per-user limit must not consume the site's shared allowance.
    The caller supplies unique counter keys for lifetime, daily, and user scopes.
    """
    # SQLite IMMEDIATE transactions serialize the read/check/write across HTTP and worker processes.
    rows = []
    for key, maximum in limits:
        row, _ = PublicCounter.objects.get_or_create(key=key)
        if row.count >= maximum:
            raise LimitReached
        rows.append(row)
    for row in rows:
        row.count += 1
        row.save(update_fields=["count"])


def reserve_model_call(payload):
    """Bound and reserve one outbound request before it can incur provider cost.

    Requests with unknown outcomes stay counted: refunding them could permit
    repeated paid calls after timeouts. This limit also covers worker retries.
    """
    if not getattr(settings, "PUBLIC_SANDBOX", False):
        return payload
    # Request middleware and background jobs both attach the workspace owner to this context.
    user_id = current().get("user_id")
    if not user_id:
        raise ProviderError("demo_limit", "A signed-in workspace is required for AI requests.")
    # Bound every outbound request, including discussion/refinement and worker retries.
    payload = {**payload, "store": False, "max_output_tokens": min(payload.get("max_output_tokens", 4096), settings.PUBLIC_OUTPUT_TOKENS)}
    if len(json.dumps(payload).encode()) > settings.PUBLIC_INPUT_BYTES:
        raise ProviderError("demo_limit", "This request is too large for the hosted demo. Use a smaller pilot or shorter papers.")
    try:
        consume([
            ("ai:total", settings.PUBLIC_TOTAL_CALL_LIMIT),
            ("ai:day:" + timezone.now().date().isoformat(), settings.PUBLIC_DAILY_CALL_LIMIT),
            (f"ai:user:{user_id}", settings.PUBLIC_USER_CALL_LIMIT),
        ])
    except LimitReached:
        raise ProviderError("demo_limit", "The demo AI allowance has been reached. Your saved work remains available; use the local installation for further AI requests.") from None
    return payload


@require_POST
@transaction.atomic
def start(request):
    """Create a session-owned account and its copied example library atomically.

    No shared owner account is used. Retrying from an authenticated browser
    returns its existing workspace without consuming another guest slot.
    """
    if not getattr(settings, "PUBLIC_SANDBOX", False) or not getattr(settings, "PUBLIC_GUEST_ACCESS", False):
        return JsonResponse({"error": "Guest access is not enabled."}, status=403)
    if request.user.is_authenticated:
        return JsonResponse(session_data(request))
    try:
        consume([("accounts:total", settings.PUBLIC_ACCOUNT_LIMIT)])
    except LimitReached:
        return JsonResponse({"error": "The demo is at capacity. Please try again later or run Cairn locally."}, status=429)
    user = get_user_model().objects.create_user(username="guest-" + uuid.uuid4().hex)
    workspaces = seed_participant(user, load_pack(settings.BASE_DIR.parent / "seed/public", allow_empty_criteria=True))
    workspace = workspaces[0]
    # Example papers provide reading material; the visitor defines the question and rubric.
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session["workspace_id"] = str(workspace.pk)
    return JsonResponse(session_data(request), status=201)


@require_POST
@api
@transaction.atomic
def upload_papers(request):
    """Validate the complete CSV before storing any papers in this workspace."""
    from .imports import elicit_records
    if request.workspace.kind != "evidence":
        raise ValueError("Select the Papers workspace to import study records.")
    if not getattr(settings, "PUBLIC_SANDBOX", False) and hasattr(request.user, "participant"):
        return JsonResponse({"error": "Study accounts use the prepared collection."}, status=403)
    files = request.FILES.getlist("file")
    if len(files) != 1 or files[0].size > 1024 * 1024:
        raise ValueError("Choose one CSV file no larger than 1 MB.")
    try:
        records = elicit_records(files[0].read())
    except UnicodeDecodeError:
        raise ValueError("Save the CSV as UTF-8 and try again.") from None
    if len(records) > 50:
        raise ValueError("Import at most 50 papers at a time.")
    if any(len(r["title"]) > 1000 or len(r["abstract"]) > 12000 or any(len(v) > 2000 for v in r["metadata"].values()) for r in records):
        raise ValueError("Each paper needs a title of at most 1,000 characters and an abstract of at most 12,000 characters; metadata fields are limited to 2,000 characters.")
    # The workspace is included in each key; identical uploads by different people stay separate.
    entries = {}
    for record in records:
        digest = hashlib.sha256(json.dumps([record["title"], record["abstract"], record["metadata"]], sort_keys=True).encode()).hexdigest()
        entries[f"public:{request.workspace.pk}:{digest}"] = record
    existing = set(request.workspace.resumes.filter(source_key__in=entries).values_list("source_key", flat=True))
    new = {key: record for key, record in entries.items() if key not in existing}
    if request.workspace.resumes.count() + len(new) > 100:
        raise ValueError("The hosted library is limited to 100 papers per workspace.")
    for key, record in new.items():
        Resume.objects.create(workspace=request.workspace, source_key=key, name=record["title"],
            resume_text=record["abstract"], extracted_text=record["abstract"], filename="", metadata=record["metadata"])
    return JsonResponse({"created": len(new), "reused": len(records) - len(new)}, status=201)


class PublicRequestLimits:
    """Limit persisted writes separately from billable model requests.

    Read-only access remains available after a write allowance is exhausted.
    This supplements, rather than replaces, CSRF and workspace authorization.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
            try:
                # Reject large bodies before parsing or persisting them, including multipart uploads.
                if len(request.body) > 1024 * 1024:
                    raise RequestDataTooBig
                user = getattr(request, "user", None)
                key = f"writes:user:{user.pk}" if user is not None and user.is_authenticated else "writes:anonymous:" + timezone.now().date().isoformat()
                consume([(key, 2000 if user is not None and user.is_authenticated else 500)])
            except RequestDataTooBig:
                return JsonResponse({"error": "The request exceeds the demo's 1 MB limit."}, status=413)
            except LimitReached:
                return JsonResponse({"error": "The demo request allowance has been reached."}, status=429)
        return self.get_response(request)
