"""Versioned, explicit tests of a saved rubric against a pilot's frozen resumes."""
import hashlib
import json
from django.db import transaction
from django.utils import timezone
from .fake_provider import require_fake_provider, screen as fake_screen
from .models import RubricTest, RubricTestAttempt
from .worker import worker_running


def current_rubric(run):
    if not run.adjustment or not run.adjustment.get("criteria"):
        raise ValueError("Save the refined rubric before testing it.")
    return [{"id": criterion["id"], "revisions": [{key: criterion[key] for key in
             ("version", "name", "instruction", "strict", "weight")}]}
            for criterion in run.adjustment["criteria"]]


def rubric_hash(criteria, settings):
    content = json.dumps({"criteria": criteria, "settings": settings}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


def current_test(run):
    if not run.adjustment:
        return None
    criteria = current_rubric(run)
    return RubricTest.objects.filter(run=run, rubric_hash=rubric_hash(criteria, run.settings_snapshot)).first()


@transaction.atomic
def create_test(run):
    run = type(run).objects.select_for_update().get(pk=run.pk)
    criteria = current_rubric(run)
    items = list(run.items.select_related("judgment", "format_job").order_by("position"))
    if not items or len(items) != run.total or any(not hasattr(item, "judgment") for item in items):
        raise ValueError("Complete the pilot review before testing the refined rubric.")
    if any(item.format_job_id and item.format_job.status != "completed" for item in items):
        raise ValueError("All pilot resume texts must be ready before testing.")
    provider = run.settings_snapshot["provider"]
    if provider == "fake":
        require_fake_provider()
    elif provider == "demo_preset":
        from .demo_presets import require_presentation_run
        require_presentation_run(run)
    elif provider != "openai":
        raise ValueError("This pilot's provider cannot run a rubric test.")
    test, created = RubricTest.objects.get_or_create(run=run,
        rubric_hash=rubric_hash(criteria, run.settings_snapshot),
        defaults={"rubric_snapshot": criteria, "settings_snapshot": run.settings_snapshot})
    if created:
        for item in items:
            attempt = RubricTestAttempt.objects.create(test=test, run_resume=item, provider=provider, status="pending")
            if provider in {"fake", "demo_preset"}:
                try:
                    if provider == "demo_preset":
                        from .demo_presets import screen as preset_screen
                        attempt.result = preset_screen(criteria, item.input_snapshot, revised=True)
                    else:
                        attempt.result = fake_screen(criteria, item.input_snapshot)
                    attempt.status = "completed"
                except ValueError as exc:
                    attempt.status, attempt.error = "failed", str(exc)
                attempt.completed_at = timezone.now()
                attempt.save()
    return test, created


def serialize_test(test):
    if not test:
        return None
    latest = {}
    for attempt in test.attempts.select_related("run_resume").order_by("run_resume__position", "number"):
        latest[attempt.run_resume_id] = attempt
    items = []
    for item in test.run.items.order_by("position"):
        attempt = latest.get(item.pk)
        items.append({"id": str(item.pk), "name": item.input_snapshot.get("name") or item.input_snapshot.get("filename") or f"Resume {item.position + 1}",
                      "position": item.position, "status": attempt.status if attempt else "pending",
                      "result": attempt.result if attempt and attempt.status == "completed" else None,
                      "error": attempt.error if attempt and attempt.status in {"failed", "interrupted"} else None,
                      "attempt": attempt.number if attempt else 0})
    return {"id": str(test.pk), "created": test.created_at.isoformat(), "criteria": test.rubric_snapshot,
            "settings": test.settings_snapshot, "items": items,
            "workerRunning": worker_running() if test.settings_snapshot["provider"] == "openai" else None}


@transaction.atomic
def retry_test_item(test, item_id):
    if test.settings_snapshot["provider"] != "openai":
        raise ValueError("Only OpenAI test attempts can be retried.")
    item = test.run.items.filter(pk=item_id).first()
    if not item:
        raise ValueError("This resume is not in the pilot.")
    attempts = list(test.attempts.filter(run_resume=item))
    latest = attempts[-1] if attempts else None
    if not latest or latest.status not in {"failed", "interrupted"} or any(a.status == "completed" for a in attempts):
        raise ValueError("Only a failed test result can be retried.")
    return RubricTestAttempt.objects.create(test=test, run_resume=item, number=latest.number + 1, provider="openai", status="pending")
