"""One local worker, short database transactions, and explicit retries only."""
import fcntl
from contextlib import contextmanager
from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from .models import ModelAttempt, RubricTestAttempt, RunResume
from .providers import openai
from .providers.types import ProviderError
from .study_log import llm_context


def worker_running():
    """Probe the OS lock, which is released even when a worker crashes."""
    try:
        with worker_lock():
            return False
    except ValueError:
        return True
    except OSError:
        return None  # Unable to inspect is not proof that the worker is offline.


@contextmanager
def worker_lock():
    path = Path(settings.DATABASES["default"]["NAME"]).resolve().with_suffix(".worker.lock")
    with path.open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another worker is already running for this database.") from None
        try:
            yield
        finally:
            fcntl.flock(file, fcntl.LOCK_UN)


def recover_interrupted():
    # Only call while holding the worker lock: no live worker can own these rows.
    values = {"status": "interrupted", "completed_at": timezone.now(), "error_code": "worker_interrupted",
              "error": "Worker stopped before saving a result. The request may have been processed; review before explicitly retrying."}
    return (ModelAttempt.objects.filter(status="running").update(**values)
            + RubricTestAttempt.objects.filter(status="running").update(**values))


@transaction.atomic
def retry_item(item_id):
    item = RunResume.objects.select_related("run").get(pk=item_id)
    if item.run.settings_snapshot["provider"] != "openai":
        raise ValueError("Only OpenAI attempts can be retried with this worker.")
    attempts = list(item.attempts.all())
    latest = attempts[-1] if attempts else None
    if any(a.status == "completed" for a in attempts) or not latest or latest.status not in {"failed", "interrupted"}:
        raise ValueError("Retry requires a failed/interrupted item with no completed result.")
    return ModelAttempt.objects.create(run_resume=item, number=latest.number + 1, provider="openai", status="pending")


@transaction.atomic
def claim_next(run_id=None):
    later = ModelAttempt.objects.filter(run_resume_id=OuterRef("run_resume_id"), number__gt=OuterRef("number"))
    queue = ModelAttempt.objects.filter(status="pending", provider="openai").annotate(has_later=Exists(later)).filter(has_later=False)
    queue = queue.filter(Q(run_resume__format_job__isnull=True) | Q(run_resume__format_job__status='completed'))
    queue = queue.exclude(run_resume__attempts__status="completed")
    if run_id:
        queue = queue.filter(run_resume__run_id=run_id)
    attempt = queue.select_related("run_resume__run").order_by("run_resume__run__created_at", "run_resume__position", "number").first()
    if attempt:
        attempt.status = "running"
        attempt.dispatched_at = timezone.now()
        attempt.save(update_fields=["status", "dispatched_at"])
    return attempt


def process_next(key, run_id=None):
    # The claim commits before network I/O, so a slow model does not hold a database write lock.
    attempt = claim_next(run_id)
    if not attempt:
        return None
    return process_attempt(attempt, key)


@transaction.atomic
def claim_test_next(run_id=None):
    later = RubricTestAttempt.objects.filter(test_id=OuterRef("test_id"), run_resume_id=OuterRef("run_resume_id"), number__gt=OuterRef("number"))
    queue = RubricTestAttempt.objects.filter(status="pending", provider="openai").annotate(has_later=Exists(later)).filter(has_later=False)
    if run_id:
        queue = queue.filter(test__run_id=run_id)
    attempt = queue.select_related("test", "run_resume").order_by("test__created_at", "run_resume__position", "number").first()
    if attempt:
        attempt.status = "running"
        attempt.dispatched_at = timezone.now()
        attempt.save(update_fields=["status", "dispatched_at"])
    return attempt


def process_test_next(key, run_id=None):
    attempt = claim_test_next(run_id)
    return process_test_attempt(attempt, key) if attempt else None


def process_test_attempt(attempt, key):
    item, test = attempt.run_resume, attempt.test
    try:
        with llm_context("rubric_test", run_resume=item, test=test.pk, attempt=attempt.number):
            response = openai.screen(test.rubric_snapshot, item.input_snapshot, test.settings_snapshot, key)
        attempt.result, attempt.status = response.result, "completed"
        meta = vars(response)
    except ProviderError as exc:
        attempt.status = "interrupted" if exc.uncertain else "failed"
        attempt.error_code, attempt.error = exc.code, str(exc)
        meta = exc.metadata
    except BaseException:
        attempt.status = "interrupted"
        attempt.error_code = "worker_interrupted"
        attempt.error = "Worker interrupted or encountered an unexpected error. Review before retrying; the provider may have processed the request."
        attempt.completed_at = timezone.now()
        attempt.save()
        raise
    for field in ("request_id", "response_id", "usage"):
        if field in meta:
            setattr(attempt, field, meta[field])
    attempt.response_model = meta.get("model", "")
    attempt.completed_at = timezone.now()
    attempt.save()
    return attempt


def process_attempt(attempt, key):
    if attempt.status == "pending":
        with transaction.atomic():
            attempt.status = "running"
            attempt.dispatched_at = timezone.now()
            attempt.save(update_fields=["status", "dispatched_at"])
    item = attempt.run_resume
    try:
        with llm_context("screening", run_resume=item, attempt=attempt.number):
            response = openai.screen(item.run.rubric_snapshot, item.input_snapshot, item.run.settings_snapshot, key)
        attempt.result = response.result
        attempt.status = "completed"
        meta = vars(response)
    except ProviderError as exc:
        attempt.status = "interrupted" if exc.uncertain else "failed"
        attempt.error_code, attempt.error = exc.code, str(exc)
        meta = exc.metadata
    except BaseException:
        # Do not log exception text: it may contain a key or provider payload.
        attempt.status = "interrupted"
        attempt.error_code = "worker_interrupted"
        attempt.error = "Worker interrupted or encountered an unexpected error. Review before retrying; the provider may have processed the request."
        attempt.completed_at = timezone.now()
        attempt.save()
        raise
    for field in ("request_id", "response_id", "usage"):
        if field in meta:
            setattr(attempt, field, meta[field])
    attempt.response_model = meta.get("model", "")
    attempt.completed_at = timezone.now()
    attempt.save()
    return attempt
