import json
from functools import wraps
from urllib.parse import urlsplit
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db.models import Case, IntegerField, Value, When
from django.http import Http404, JsonResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import WORKSPACE_KINDS, Criterion, Resume, Workspace, is_participant
from .services import RevisionConflict, save_criterion
from .imports import MAX_FILE_BYTES, import_malt_rows, import_resume_files
from .formatting import batch_status, start_batch
from .providers.types import ProviderError


def body(request):
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Send a valid JSON object.")
    if not isinstance(data, dict):
        raise ValueError("Send a valid JSON object.")
    return data


def api(view):
    @wraps(view)
    @never_cache
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Sign in to access your workspace."}, status=401)
        try:
            request.workspace = current_workspace(request)
            if request.workspace is None:
                raise Http404
            return view(request, *args, **kwargs)
        except Http404:
            return JsonResponse({"error": "Not found."}, status=404)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        except RevisionConflict as exc:
            return JsonResponse({"error": str(exc)}, status=409)
    return wrapped


def current_workspace(request):
    """Resolve a session selection only within the authenticated user's workspaces.

    A guessed or stale workspace UUID cannot grant access to another owner.
    """
    workspaces = Workspace.objects.filter(owner=request.user, demo_session=request.session.get("demo_session", "live")).order_by("created_at")
    selected = request.session.get("workspace_id")
    return (workspaces.filter(pk=selected).first() if selected else None) or workspaces.first()


def serialize_workspace(workspace):
    return {"id": str(workspace.pk), "name": workspace.name, "kind": workspace.kind,
            "review_question": workspace.review_question, "question_version": workspace.question_version,
            "text_scope": workspace.seed.get("text_scope", "abstract") if workspace.kind == "evidence" else None}


def serialize_criterion(c):
    return {"id": str(c.pk), "revisions": [
        {"version": r.version, "name": r.name, "instruction": r.instruction,
         "strict": r.strict, "weight": r.weight, "created_at": r.created_at.isoformat()}
        for r in c.revisions.all()
    ]}


def serialize_resume(p):
    # Explicit allowlist: source records and historical judgments never reach this API.
    return {"id": str(p.pk), **{key: getattr(p, key) for key in (
        "name", "resume_text", "resume_html", "filename", "metadata"
    )}}


def browseable_source_workspaces(request):
    """Demo paper browsing also shows this owner's live papers, without adding them to demo pilots."""
    workspaces = [request.workspace]
    if request.workspace.kind == "evidence" and request.workspace.demo_session != "live":
        live = Workspace.objects.filter(owner=request.user, kind="evidence", demo_session="live").first()
        if live:
            workspaces.append(live)
    return workspaces


def direct_local_request(request):
    # Proxies/tunnels may connect over loopback; do not trust forwarded requests.
    return (
        request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
        and urlsplit(f"//{request.get_host()}").hostname in {"localhost", "127.0.0.1", "::1"}
        and not any(key == "HTTP_FORWARDED" or key.startswith("HTTP_X_FORWARDED_") for key in request.META)
    )


def local_auto_login(request):
    return settings.DEBUG and settings.DEV_AUTO_LOGIN and direct_local_request(request)


def can_manage_settings(request):
    owners = Workspace.objects.filter(owner__participant__isnull=True)
    return (settings.DEBUG and settings.LOCAL_KEY_SETUP_ENABLED and direct_local_request(request)
            and request.user.is_authenticated and not is_participant(request.user)
            and owners.values("owner").distinct().count() == 1 and owners.filter(owner=request.user).exists())


def session_data(request):
    workspace = current_workspace(request) if request.user.is_authenticated else None
    existing = {w.kind: w for w in Workspace.objects.filter(owner=request.user, demo_session=request.session.get("demo_session", "live"))} if workspace else {}
    participant = is_participant(request.user)
    return {"csrfToken": get_token(request), "user": request.user.username if workspace else None,
            "workspace": serialize_workspace(workspace) if workspace else None,
            # Every kind is listed; one without an id is created on first selection.
            # Participants see only the workspaces their seed pack created.
            "workspaces": [serialize_workspace(existing[kind]) if kind in existing else {"id": None, "name": label, "kind": kind}
                           for kind, label in WORKSPACE_KINDS if kind in existing or not participant] if workspace else [],
            "environment": "public" if getattr(settings, "PUBLIC_SANDBOX", False) else "development",
            "publicSandbox": getattr(settings, "PUBLIC_SANDBOX", False),
            "guestAccess": getattr(settings, "PUBLIC_GUEST_ACCESS", False),
            "aiCallLimit": getattr(settings, "PUBLIC_USER_CALL_LIMIT", None),
            "autoLogin": local_auto_login(request), "canManageSettings": can_manage_settings(request),
            "participant": participant, "studyLogging": settings.STUDY_LOGGING,
            "demoEnabled": request.session.get("demo_session", "live") != "live",
            "screening": {"provider": settings.SCREENING_PROVIDER, "model": settings.SCREENING_MODEL if settings.SCREENING_PROVIDER == "openai" else "deterministic-v1"}}


@require_GET
def health(request):
    return JsonResponse({"status": "ok", "phase": 4, "environment": "public" if getattr(settings, "PUBLIC_SANDBOX", False) else "development"})


@require_GET
def root(request):
    return HttpResponseRedirect(settings.FRONTEND_URL)


@require_GET
@never_cache
def session(request):
    if local_auto_login(request) and not request.user.is_authenticated:
        # Participants always sign in with their own access code; only the owner is signed in automatically.
        owners = list(get_user_model().objects.filter(is_active=True, workspaces__isnull=False, participant__isnull=True).distinct()[:2])
        if not owners:
            return JsonResponse({"error": "No local workspace exists yet. Run make migrate and make owner, then retry."}, status=503)
        if len(owners) != 1:
            return JsonResponse({"error": "Automatic sign-in requires one workspace owner. Set SCREENING_DEV_AUTO_LOGIN=0 and restart the backend to sign in manually."}, status=409)
        login(request, owners[0], backend="django.contrib.auth.backends.ModelBackend")
    return JsonResponse(session_data(request))


@require_POST
@never_cache
def sign_in(request):
    try:
        data = body(request)
        if not all(isinstance(data.get(k), str) and 0 < len(data[k]) <= 256 for k in ("username", "password")):
            raise ValueError("Enter your username and password.")
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    user = authenticate(request, username=data["username"], password=data["password"])
    if user is None or not Workspace.objects.filter(owner=user).exists():
        return JsonResponse({"error": "Invalid username or password."}, status=401)
    login(request, user)
    return JsonResponse(session_data(request))


@require_POST
@api
def select_workspace(request):
    """Switch this session to the owner's workspace of the requested kind, creating it if needed."""
    labels = dict(WORKSPACE_KINDS)
    kind = body(request).get("kind")
    if kind not in labels:
        raise ValueError("Choose a resume, evidence, or trajectory workspace.")
    if is_participant(request.user) and not Workspace.objects.filter(owner=request.user, kind=kind).exists():
        raise ValueError("This study account does not include that workspace.")
    workspace, _ = Workspace.objects.get_or_create(owner=request.user, kind=kind,
        demo_session=request.session.get("demo_session", "live"), defaults={"name": labels[kind]})
    request.session["workspace_id"] = str(workspace.pk)
    return JsonResponse(session_data(request))


@require_POST
@never_cache
def sign_out(request):
    logout(request)
    return JsonResponse(session_data(request))


def csrf_failure(request, reason=""):
    return JsonResponse({"error": "Your session token expired. Reload the page and try again."}, status=403)


@require_http_methods(["GET", "POST"])
@api
def criteria(request):
    if request.method == "POST":
        c = save_criterion(request.workspace, body(request))
        return JsonResponse(serialize_criterion(c), status=201)
    return JsonResponse({"criteria": [serialize_criterion(c) for c in request.workspace.criteria.filter(active=True).prefetch_related("revisions")]})


@require_POST
@api
def remove_criterion(request, criterion_id):
    data = body(request)
    if str(request.workspace.pk) != data.get("workspace_id"):
        raise RevisionConflict("The active workspace changed. Reload before removing a criterion.")
    criterion = get_object_or_404(Criterion, workspace=request.workspace, pk=criterion_id)
    version = data.get("expected_version")
    if type(version) is not int or not Criterion.objects.filter(pk=criterion.pk, version=version).update(active=False):
        raise RevisionConflict("The criterion changed. Reload before removing it.")
    return JsonResponse({"removed": str(criterion.pk)})


@require_http_methods(["GET", "POST"])
@api
def criterion(request, criterion_id):
    get_object_or_404(Criterion, pk=criterion_id, workspace=request.workspace, active=True)
    if request.method == "POST":
        c = save_criterion(request.workspace, body(request), criterion_id)
        return JsonResponse(serialize_criterion(c))
    c = get_object_or_404(Criterion.objects.prefetch_related("revisions"), workspace=request.workspace, pk=criterion_id)
    return JsonResponse(serialize_criterion(c))


@require_GET
@api
def resumes(request):
    try:
        offset = int(request.GET.get("offset", 0))
        limit = int(request.GET.get("limit", 20))
    except ValueError:
        raise ValueError("Offset and limit must be integers.")
    if offset < 0 or not 1 <= limit <= 50:
        raise ValueError("Offset must be nonnegative and limit must be between 1 and 50.")
    qs = (Resume.objects.filter(workspace__in=browseable_source_workspaces(request))
          .annotate(demo_first=Case(When(workspace=request.workspace, then=Value(0)),
                                    default=Value(1), output_field=IntegerField()))
          .order_by("demo_first", "created_at", "id"))
    query = request.GET.get("q", "").strip()
    if len(query) > 200:
        raise ValueError("Search is limited to 200 characters.")
    if query:
        qs = qs.filter(name__icontains=query)
    return JsonResponse({"total": qs.count(), "resumes": [serialize_resume(p) for p in qs[offset:offset + limit]]})


@require_POST
@api
def upload_resumes(request):
    if is_participant(request.user):
        return JsonResponse({"error": "Study accounts use the prepared sources; uploading is turned off."}, status=403)
    files = request.FILES.getlist("files")
    if not files:
        raise ValueError("Choose one or more PDF or DOCX resumes.")
    if len(files) > 50:
        raise ValueError("Upload no more than 50 resumes at once.")
    if any(file.size > MAX_FILE_BYTES for file in files):
        raise ValueError("Each resume must be 20 MB or smaller.")
    if sum(file.size for file in files) > 100 * 1024 * 1024:
        raise ValueError("Upload no more than 100 MB at once.")
    if request.workspace.kind != "resume":
        raise ValueError("Upload resumes in the resume workspace. Import study records with make import-evidence.")
    return JsonResponse(import_resume_files(((file.name, file.read()) for file in files), request.workspace), status=201)


@require_POST
@api
def import_malt(request):
    if is_participant(request.user):
        return JsonResponse({"error": "Study accounts use the prepared sources; importing is turned off."}, status=403)
    data = body(request)
    if not isinstance(data.get("token", ""), str) or len(data.get("token", "")) > 512:
        raise ValueError("Enter a valid Hugging Face read token.")
    return JsonResponse(import_malt_rows(request.workspace, config=data.get("config", "default"),
        split=data.get("split", "public"), offset=data.get("offset", 0),
        count=data.get("count", 1), token=data.get("token", "")), status=201)


@require_http_methods(["GET", "POST"])
@api
def format_resumes(request):
    if request.method == "GET":
        return JsonResponse({"batch": batch_status(request.workspace)})
    if is_participant(request.user):
        return JsonResponse({"error": "Study accounts use the prepared sources; AI formatting is turned off."}, status=403)
    try:
        batch, created = start_batch(request.workspace)
    except ProviderError as exc:
        return JsonResponse({"error": str(exc)}, status=503)
    return JsonResponse({"batch": batch}, status=201 if created else 200)


@require_GET
@api
def resume(request, resume_id):
    return JsonResponse(serialize_resume(get_object_or_404(
        Resume, pk=resume_id, workspace__in=browseable_source_workspaces(request))))
