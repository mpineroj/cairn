"""Append-only study log: every provider call and every state-changing participant request.

Logging never changes the outcome of the work it records. A failure to write a log row is
reported without its exception text and the original request or provider call proceeds.
"""
import contextvars
import hashlib
import json
import logging
import time
from contextlib import contextmanager

from django.conf import settings

logger = logging.getLogger(__name__)
_context = contextvars.ContextVar("study_log_context", default=None)

SECRET_FIELDS = {"api_key", "apikey", "password", "secret", "token", "key"}
REDACTED = "[redacted]"
MAX_STORED_BYTES = 512 * 1024
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
UNLOGGED_PATHS = {"/api/events/"}  # Interaction events are stored in their own table.


def enabled():
    return getattr(settings, "STUDY_LOGGING", True)


def current():
    return _context.get() or {}


@contextmanager
def llm_context(source, *, run_resume=None, workspace=None, **ref):
    """Label provider calls made inside this block and link them to a pilot and participant."""
    values = {**current(), "source": source}
    if run_resume is not None:
        values.update(run_id=str(run_resume.run_id), run_resume_id=str(run_resume.pk))
        workspace = workspace or run_resume.run.workspace
    if workspace is not None:
        values.update(workspace_id=str(workspace.pk), user_id=workspace.owner_id)
    values["ref"] = {**values.get("ref", {}), **{name: str(value) for name, value in ref.items()}}
    token = _context.set(values)
    try:
        yield
    finally:
        _context.reset(token)


def redact(value):
    if isinstance(value, dict):
        return {k: REDACTED if isinstance(k, str) and k.lower() in SECRET_FIELDS else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def decode(raw):
    """Return (parsed JSON or None, raw text when it is not JSON)."""
    if raw is None:
        return None, ""
    text = raw[:MAX_STORED_BYTES].decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)[:MAX_STORED_BYTES]
    try:
        return json.loads(text), ""
    except ValueError:
        return None, text


def _report(kind, exc):
    # Never log exception text: it can contain participant or provider content.
    logger.error("Study log could not record a %s (%s).", kind, type(exc).__name__)


def record_llm_call(payload, *, raw=None, meta=None, error=None, interrupted=False, started=None):
    if not enabled():
        return
    from .models import LLMCall
    meta = meta or {}
    context = current()
    response, response_text = decode(raw)
    if interrupted:
        status = "interrupted"
    elif error is not None:
        status = "uncertain" if getattr(error, "uncertain", False) else "failed"
    else:
        status = "completed"
    fmt = payload.get("text", {}).get("format", {}) if isinstance(payload.get("text"), dict) else {}
    try:
        LLMCall.objects.create(
            source=context.get("source") or fmt.get("name") or "unlabeled",
            user_id=context.get("user_id"), workspace_id=context.get("workspace_id", ""),
            run_id=context.get("run_id", ""), run_resume_id=context.get("run_resume_id", ""), ref=context.get("ref", {}),
            app_version=settings.APP_VERSION, requested_model=str(payload.get("model", ""))[:200], request=payload,
            response=response, response_text=response_text, status=status,
            error_code=getattr(error, "code", "worker_interrupted" if interrupted else "")[:80],
            error=str(error) if error is not None else "",
            request_id=meta.get("request_id", ""), response_id=meta.get("response_id", ""), usage=meta.get("usage", {}),
            latency_ms=round((time.perf_counter() - started) * 1000) if started is not None else None)
    except Exception as exc:  # noqa: BLE001 - logging must not change the recorded outcome.
        _report("provider call", exc)


def _session_hash(request):
    key = getattr(getattr(request, "session", None), "session_key", None)
    return hashlib.sha256(key.encode()).hexdigest()[:16] if key else ""


def _request_body(request):
    if request.content_type != "application/json":
        return None
    try:
        return redact(json.loads(request.body or b"null"))
    except ValueError:
        return {"unparsed": request.body[:MAX_STORED_BYTES].decode("utf-8", errors="replace")}


def _multipart(request):
    """Form fields and file metadata, read only after the view has parsed the upload."""
    if not request.content_type.startswith("multipart/"):
        return None, []
    try:
        fields = redact({k: v for k, v in request.POST.lists()})
        files = [{"field": field, "name": f.name, "size": f.size, "content_type": f.content_type}
                 for field, items in request.FILES.lists() for f in items]
        return fields, files
    except Exception as exc:  # noqa: BLE001
        _report("upload description", exc)
        return None, []


def _response_body(response):
    if getattr(response, "streaming", False) or not response.get("Content-Type", "").startswith("application/json"):
        return None, False
    if len(response.content) > MAX_STORED_BYTES:
        return {"sha256": hashlib.sha256(response.content).hexdigest(), "bytes": len(response.content)}, True
    try:
        return redact(json.loads(response.content)), False
    except ValueError:
        return None, False


class StudyLogMiddleware:
    """Record every state-changing /api/ request with its body and response; reads are not logged."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        token = _context.set({**current(), "user_id": user.pk}) if user is not None and user.is_authenticated else None
        try:
            if (not enabled() or request.method not in MUTATING_METHODS or not request.path.startswith("/api/")
                    or request.path in UNLOGGED_PATHS):
                return self.get_response(request)
            body = _request_body(request)
            started = time.perf_counter()
            response = self.get_response(request)
            self.record(request, response, body, started)
            return response
        finally:
            if token is not None:
                _context.reset(token)

    def record(self, request, response, body, started):
        from .models import RequestLog
        fields, files = _multipart(request)
        payload, truncated = _response_body(response)
        user = getattr(request, "user", None)
        workspace = getattr(request, "workspace", None)
        try:
            RequestLog.objects.create(
                user_id=user.pk if user is not None and user.is_authenticated else None,
                session=_session_hash(request), workspace_id=str(workspace.pk) if workspace is not None else "",
                app_version=settings.APP_VERSION, method=request.method, path=request.path[:500],
                query=redact({k: v for k, v in request.GET.lists()}), body=body if fields is None else fields, files=files,
                status_code=response.status_code, response=payload, response_truncated=truncated,
                latency_ms=round((time.perf_counter() - started) * 1000))
        except Exception as exc:  # noqa: BLE001
            _report("request", exc)
