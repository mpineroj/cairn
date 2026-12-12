"""Final pilot review. Manual revisions only; no optimizer or provider calls."""
from django.db import transaction
from django.utils import timezone
from .models import ScreeningRun
from .services import RevisionConflict, save_criterion, validate_revision


def text(value):
    if not isinstance(value, str) or len(value) > 20000:
        raise ValueError("Notes and feedback must be text of at most 20,000 characters.")
    return value


@transaction.atomic
def save_adjustment(run, data):
    # Serialize competing final reviews, including rubric-only saves.
    saved = ScreeningRun.objects.select_for_update().get(pk=run.pk)
    previous = saved.adjustment
    version = previous["version"] if previous else 0
    if type(data.get("version")) is not int or data["version"] != version:
        raise RevisionConflict("This final review changed in another window. Reopen the pilot before saving again.")
    items = list(saved.items.select_related("judgment").prefetch_related("discussions__messages"))
    if (not items or len(items) < saved.settings_snapshot.get("target", saved.total)
            or any(not hasattr(item, "judgment") for item in items)):
        raise ValueError("Submit a judgment for every resume before adjusting the rubric.")
    baseline = previous["criteria"] if previous else [
        {"id": c["id"], **c["revisions"][-1]} for c in saved.rubric_snapshot
    ]
    baseline = [{**criterion, "weight": criterion.get("weight", "medium")} for criterion in baseline]
    criteria = data.get("criteria")
    if (not isinstance(criteria, list) or len(criteria) != len(baseline)
            or any(not isinstance(c, dict) for c in criteria)
            or [c.get("id") for c in criteria] != [c["id"] for c in baseline]):
        raise ValueError("Review the criteria used in this pilot.")
    reviews = data.get("resumes")
    if not isinstance(reviews, list) or len(reviews) != len(items):
        raise ValueError("Include final notes for every resume in this pilot.")
    clean_reviews = []
    ids = {c["id"] for c in baseline}
    for item, review in zip(items, reviews):
        if not isinstance(review, dict) or review.get("id") != str(item.pk):
            raise ValueError("Final notes must match this pilot's resumes in order.")
        feedback = review.get("feedback")
        if not isinstance(feedback, dict) or not set(feedback) <= ids:
            raise ValueError("Feedback must refer to criteria in this pilot.")
        messages = review.get("messages")
        expected = {f"{d.mode}:{m.pk}" for d in item.discussions.all()
                    for m in d.messages.all() if m.role == "reviewer"}
        if not isinstance(messages, dict) or set(messages) != expected:
            raise ValueError("Final debate feedback must match the reviewer's messages.")
        clean_review = {"id": str(item.pk), "notes": text(review.get("notes")),
                        "feedback": {k: text(v) for k, v in feedback.items()},
                        "messages": {k: text(v) for k, v in messages.items()}}
        original = previous["resumes"][len(clean_reviews)] if previous else {
            "id": str(item.pk), "notes": item.judgment.notes,
            "feedback": item.judgment.feedback,
            "messages": {f"{d.mode}:{m.pk}": m.content for d in item.discussions.all()
                         for m in d.messages.all() if m.role == "reviewer"},
        }
        if clean_review != original:
            raise ValueError("Resume notes and feedback cannot be edited during rubric adjustment.")
        clean_reviews.append(original)
    clean_criteria = []
    reflection = text(data.get("reflection", previous.get("reflection", "") if previous else ""))
    for draft, original in zip(criteria, baseline):
        values = validate_revision(draft)
        if type(draft.get("version")) is not int or draft["version"] != original["version"]:
            raise RevisionConflict("The rubric revision does not match this pilot's review.")
        next_version = original["version"]
        if any(values[key] != original[key] for key in values):
            criterion = save_criterion(saved.workspace, {**values, "expected_version": next_version}, original["id"])
            next_version = criterion.version
        clean_criteria.append({"id": original["id"], "version": next_version, **values})
    result = {"version": version + 1, "criteria": clean_criteria, "resumes": clean_reviews,
              "reflection": reflection,
              "saved_at": timezone.now().isoformat()}
    expected = {"adjustment__version": version} if previous else {"adjustment__isnull": True}
    if not ScreeningRun.objects.filter(pk=run.pk, **expected).update(adjustment=result):
        raise RevisionConflict("This final review changed in another window. Reopen the pilot before saving again.")
    run.adjustment = result
