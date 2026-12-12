"""Saved run actions and the single serialization boundary for reveal."""
import uuid
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .decisions import ANSWERS, DECISIONS, text_field
from .formatting import job_for_pilot
from .discussions import serialize_discussions
from .fake_provider import require_fake_provider, screen
from .models import HumanJudgment, ModelAttempt, Resume, RunResume, ScreeningRun
from .services import RevisionConflict
from .providers import run_settings
from .metrics import run_metrics
from .worker import worker_running


@transaction.atomic
def create_run(workspace, data):
    try:
        request_id = uuid.UUID(str(data.get("request_id", "")))
    except ValueError:
        raise ValueError("A valid run creation request ID is required.")
    count = data.get("count")
    if type(count) is not int or not 1 <= count <= 50:
        raise ValueError("Choose between 1 and 50 resumes.")
    if workspace.demo_session != "live" and (count not in ((1, 2) if workspace.kind != "resume" else (2,))):
        raise ValueError("Demo paper and trajectory pilots use one or two examples; demo resume pilots use two.")
    presentation = data.get("presentation") is True
    if presentation and getattr(settings, "PUBLIC_SANDBOX", False):
        raise ValueError("Scripted presentation mode is unavailable in the public sandbox.")
    if presentation and (workspace.demo_session == "live" or workspace.kind != "evidence" or count != 1):
        raise ValueError("The presentation preset is limited to a one-paper demo pilot.")
    supplied = data.get("review_question")
    if supplied is not None:
        if not isinstance(supplied, dict) or supplied.get("workspace_id") != str(workspace.pk):
            raise ValueError("Reopen the pilot in the active workspace.")
        question = text_field(supplied.get("text"), "Review question", limit=4000, required=True).strip()
    existing = ScreeningRun.objects.filter(workspace=workspace, request_id=request_id).first()
    if existing:
        if existing.settings_snapshot.get("target", existing.total) != count:
            raise RevisionConflict("This creation request already launched a different number of resumes.")
        if supplied is not None and existing.settings_snapshot.get("review_question", {}).get("text") != question:
            raise RevisionConflict("This request already launched a pilot with a different question.")
        return existing, False
    workspace.refresh_from_db()
    if supplied is not None:
        if type(supplied.get("expected_version")) is not int or supplied["expected_version"] != workspace.question_version:
            raise RevisionConflict("The saved question changed. Reload the workspace before launching a pilot.")
        if question != workspace.review_question:
            workspace.review_question = question
            workspace.question_version += 1
            workspace.save(update_fields=["review_question", "question_version"])
    config = run_settings(workspace.kind, workspace.seed.get("text_scope", "abstract"))
    config["review_question"] = {"text": workspace.review_question, "version": workspace.question_version}
    if presentation:
        from .demo_presets import PROVIDER
        config = {**config, "provider": PROVIDER, "model": "Scripted demo response"}
    if workspace.seed:
        config = {**config, "seed": workspace.seed}
    library = Resume.objects.filter(workspace=workspace)
    rubric = []
    for c in workspace.criteria.filter(active=True).prefetch_related("revisions"):
        r = list(c.revisions.all())[-1]
        rubric.append({"id": str(c.pk), "revisions": [{"version": r.version, "name": r.name,
                       "instruction": r.instruction, "strict": r.strict, "weight": r.weight,
                       "created_at": r.created_at.isoformat()}]})
    if not rubric:
        raise ValueError("Create at least one criterion before launching a pilot.")
    if workspace.demo_session != "live":
        from .demo import DEMO_SOURCES, demo_comments_for_run
        source_keys = [f"demo:{workspace.demo_session}:{workspace.kind}:{source['slug']}"
                       for source in DEMO_SOURCES[workspace.kind]]
        sources_by_key = {source.source_key: source for source in library.filter(source_key__in=source_keys)}
        if len(sources_by_key) != len(source_keys):
            raise ValueError("The demo needs its two curated examples.")
        resumes = [sources_by_key[key] for key in source_keys[:count]]
        config = {**config, "resume_order": "demo-fixed", "target": count, "demo": True}
        run = ScreeningRun.objects.create(workspace=workspace, request_id=request_id, total=count,
            rubric_snapshot=rubric, settings_snapshot=config,
            demo_comment_templates=demo_comments_for_run(workspace.kind, rubric, resumes))
        for position, resume in enumerate(resumes):
            queue_resume(run, resume, position)
        return run, True
    if workspace.seed and workspace.seed.get("order", "fixed") == "fixed":
        # Study seed packs: every participant reviews the same sources in pack order, without choosing the next one.
        resumes = list(library.order_by("source_key")[:count])
        if len(resumes) != count:
            raise ValueError("There are not enough imported resumes for this run.")
        config = {**config, "resume_order": "seed-fixed", "target": count}
        run = ScreeningRun.objects.create(workspace=workspace, request_id=request_id, total=count,
            rubric_snapshot=rubric, settings_snapshot=config)
        for position, resume in enumerate(resumes):
            queue_resume(run, resume, position)
        return run, True
    if data.get("routing") is True:
        # Evidence routing: the first resume is random; the reviewer picks each later one, up to the target.
        first = library.order_by("?").first()
        if not first:
            raise ValueError("There are not enough imported resumes for this run.")
        config = {**config, "resume_order": "reviewer-routed", "target": count}
        run = ScreeningRun.objects.create(workspace=workspace, request_id=request_id, total=1,
            rubric_snapshot=rubric, settings_snapshot=config)
        queue_resume(run, first, 0)
        return run, True
    resumes = list(library.order_by("source_key", "id")[:count])
    if len(resumes) != count:
        raise ValueError("There are not enough imported resumes for this run.")
    run = ScreeningRun.objects.create(workspace=workspace, request_id=request_id, total=count,
        rubric_snapshot=rubric, settings_snapshot=config)
    for position, resume in enumerate(resumes):
        queue_resume(run, resume, position)
    return run, True


def queue_resume(run, resume, position):
    """Freeze the resume's inputs into the run and queue its model screening."""
    snapshot = {"id": str(resume.pk), **{key: getattr(resume, key) for key in (
        "name", "resume_text", "resume_html", "filename")}}
    if run.workspace.kind in ("evidence", "trajectory"):
        # Structured sources freeze their kind and metadata with the text.
        snapshot.update(kind=run.workspace.kind, metadata=resume.metadata)
    format_job = (job_for_pilot(run.workspace, resume)
                  if run.settings_snapshot["provider"] == "openai" and run.workspace.kind == "resume"
                  and not run.settings_snapshot.get("demo")
                  and run.settings_snapshot.get("seed", {}).get("ai_formatting", True) else None)
    item = RunResume.objects.create(run=run, resume=resume, position=position, input_snapshot=snapshot, format_job=format_job)
    attempt = ModelAttempt.objects.create(run_resume=item, provider=run.settings_snapshot["provider"], status="pending")
    if run.settings_snapshot["provider"] not in {"fake", "demo_preset"}:
        return item  # The worker executes real requests after this transaction commits.
    # The fake provider is immediate and network-free.
    try:
        if run.settings_snapshot["provider"] == "demo_preset":
            from .demo_presets import screen as preset_screen
            attempt.result = preset_screen(run.rubric_snapshot, snapshot)
        else:
            attempt.result = screen(run.rubric_snapshot, snapshot)
        attempt.status = "completed"
    except ValueError as exc:
        attempt.status = "failed"
        attempt.error = str(exc)
    attempt.completed_at = timezone.now()
    attempt.save()
    return item


ROUTED_LIMIT = 200


@transaction.atomic
def add_resume(run, data):
    """Evidence routing: append the resume the reviewer chose, or a random one ("Choose for me").
    Choosing the same resume again is a no-op."""
    if run.settings_snapshot.get("demo"):
        raise ValueError("Demo pilots have a fixed set of examples selected at launch.")
    if data.get("random") is True:
        resume = Resume.objects.filter(workspace=run.workspace).exclude(pk__in=run.items.values("resume_id")).order_by("?").first()
        if not resume:
            raise ValueError("Every imported resume is already in this pilot.")
    else:
        try:
            resume = Resume.objects.get(pk=uuid.UUID(str(data.get("resume_id", ""))), workspace=run.workspace)
        except (ValueError, Resume.DoesNotExist):
            raise ValueError("Choose a resume from the matches.")
    existing = run.items.filter(resume=resume).first()
    if existing:
        return existing
    run = ScreeningRun.objects.select_for_update().get(pk=run.pk)
    limit = run.settings_snapshot.get("target", ROUTED_LIMIT)
    if run.total >= limit:
        raise ValueError(f"This pilot already has its {limit} resumes.")
    item = queue_resume(run, resume, run.items.count())
    run.total += 1
    run.save(update_fields=["total"])
    return item


@transaction.atomic
def submit_judgment(item, data):
    if item.format_job_id and item.format_job.status != 'completed':
        raise ValueError('Wait for resume formatting to finish before submitting a judgment.')
    decision = data.get("decision")
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise ValueError("Choose Include, Maybe, or Exclude.")
    score = data.get("score")
    if type(score) is not int or not 1 <= score <= 5:
        raise ValueError("Score must be an integer from 1 to 5.")
    notes = text_field(data.get("notes", ""), "Notes")
    from .discussions import MAX_MESSAGES, MAX_PASSAGES, MESSAGE_LIMIT
    from .models import Discussion, DiscussionMessage
    from .prompts import discussion_prompt, in_resume
    comments = data.get("initial_comments", [])
    if not isinstance(comments, list) or len(comments) > MAX_MESSAGES // 2:
        raise ValueError(f"Record at most {MAX_MESSAGES // 2} comments.")
    valid_criterion_ids = {c["id"] for c in item.run.rubric_snapshot}
    validated_comments = []
    for comment in comments:
        if not isinstance(comment, dict):
            raise ValueError("Each comment needs text and optional resume passages.")
        content = text_field(comment.get("content"), "Comment", limit=MESSAGE_LIMIT, required=True).strip()
        quotes = comment.get("quotes", [])
        criterion_ids = comment.get("criterion_ids", [])
        if not isinstance(quotes, list) or len(quotes) > MAX_PASSAGES:
            raise ValueError(f"Select at most {MAX_PASSAGES} passages for one comment.")
        quotes = [text_field(q, "Passage", limit=2000, required=True).strip() for q in quotes]
        if any(not in_resume(q, item.input_snapshot) for q in quotes):
            raise ValueError("Comment passages must be selected from this resume text.")
        if (not isinstance(criterion_ids, list) or len(criterion_ids) > len(valid_criterion_ids) or
                any(type(criterion_id) is not str or criterion_id not in valid_criterion_ids for criterion_id in criterion_ids) or
                len(set(criterion_ids)) != len(criterion_ids)):
            raise ValueError("Select rubrics from this run without duplicates.")
        validated_comments.append({"content": content, "quotes": quotes, "criterion_ids": criterion_ids})
    criterion_judgments = data.get("criterion_judgments", {})
    ids = {c["id"] for c in item.run.rubric_snapshot}
    if (not isinstance(criterion_judgments, dict) or not set(criterion_judgments) <= ids
            or any(type(answer) is not str or answer not in ANSWERS for answer in criterion_judgments.values())):
        raise ValueError("Rubric judgments must use Yes, Maybe, or No for criteria in this run.")
    values = {"decision": decision, "score": score, "notes": notes, "criterion_judgments": criterion_judgments,
              "initial_comments": validated_comments}
    judgment, created = HumanJudgment.objects.get_or_create(run_resume=item, defaults=values)
    if not created and any(getattr(judgment, key) != value for key, value in values.items()):
        raise RevisionConflict("The original judgment is already saved. Use a post-reveal override to revise it.")
    if created and validated_comments:
        discussion = Discussion.objects.create(run_resume=item, mode="margin", prompt_version=discussion_prompt("margin", item.input_snapshot)[0])
        DiscussionMessage.objects.bulk_create([DiscussionMessage(
            discussion=discussion, position=position, role="reviewer", content=comment["content"],
            quotes=comment["quotes"], criterion_ids=comment["criterion_ids"], thread=position + 1,
        ) for position, comment in enumerate(validated_comments)])
    return judgment


@transaction.atomic
def save_overrides(item, data):
    judgment = HumanJudgment.objects.filter(run_resume=item).first()
    if not judgment or not judgment.revealed_at:
        raise RevisionConflict("Submit your independent judgment and reveal the result before adding overrides.")
    overall = data.get("overall_override", "")
    if not isinstance(overall, str) or overall not in DECISIONS | {""}:
        raise ValueError("Invalid overall override.")
    ids = {c["id"] for c in item.run.rubric_snapshot}
    overrides, feedback = data.get("overrides", {}), data.get("feedback", {})
    for mapping in (overrides, feedback):
        if not isinstance(mapping, dict) or not set(mapping) <= ids:
            raise ValueError("Overrides must refer to criteria in this run.")
    if any(not isinstance(v, str) or v not in ANSWERS | {""} for v in overrides.values()):
        raise ValueError("Invalid criterion override.")
    for value in feedback.values():
        text_field(value, "Feedback")
    expected = data.get("expected_version")
    if type(expected) is not int or expected < 0:
        raise ValueError("The current override version is required.")
    values = {"overall_override": overall, "overrides": overrides, "feedback": feedback}
    # A retry after a lost response is harmless; a stale different edit is rejected.
    if judgment.override_version in {expected, expected + 1} and all(getattr(judgment, k) == v for k, v in values.items()):
        return
    if not HumanJudgment.objects.filter(pk=judgment.pk, override_version=expected).update(
        **values, override_version=expected + 1, overrides_updated_at=timezone.now()
    ):
        raise RevisionConflict("Overrides changed in another window. Reopen the run before editing them.")


def serialize_judgment(judgment, draft_comments=None):
    if not judgment:
        return {"decision": "", "score": None, "notes": "", "initial_comments": draft_comments or [], "submitted": False,
                "criterion_judgments": {}, "overrides": {}, "feedback": {}, "overall_override": "", "override_version": 0}
    return {"decision": judgment.decision, "score": judgment.score, "notes": judgment.notes,
            "initial_comments": judgment.initial_comments,
            "criterion_judgments": judgment.criterion_judgments,
            "submitted": True, "submitted_at": judgment.submitted_at.isoformat(),
            "revealed_at": judgment.revealed_at.isoformat() if judgment.revealed_at else None,
            "overrides": judgment.overrides, "feedback": judgment.feedback,
            "overall_override": judgment.overall_override, "override_version": judgment.override_version}


def serialize_run(run, detail=False):
    """Build the response while enforcing the independent-judgment boundary.

    Hidden assessments are omitted on the server, not merely concealed by the UI.
    Original judgments and later overrides remain separate in the payload.
    """
    if run.settings_snapshot.get("provider") == "fake":
        require_fake_provider()
    items = list(run.items.select_related("judgment", "format_job").prefetch_related("attempts", "discussions__messages"))
    results, judgments, discussions = [], [], []
    for item in items:
        judgment = getattr(item, "judgment", None)
        if detail:
            attempts = list(item.attempts.all())
            attempt = attempts[-1] if attempts else None
            if not judgment:
                results.append(None)  # Do not even serialize hidden output into the response.
            elif attempt and attempt.status == "completed" and attempt.result:
                if not judgment.revealed_at:
                    now = timezone.now()
                    HumanJudgment.objects.filter(pk=judgment.pk, revealed_at__isnull=True).update(revealed_at=now)
                    judgment.refresh_from_db()
                results.append({"status": "completed", "provider": attempt.provider, "result": attempt.result})
            else:
                results.append({"status": "failed" if attempt and attempt.status in {"failed", "interrupted"} else "pending",
                                "provider": run.settings_snapshot["provider"], "result": None,
                                "error": attempt.error if attempt and attempt.status in {"failed", "interrupted"} else None})
            # Pending results expose only the reviewer's original comments, never a prior model reply.
            revealed = results[-1] and results[-1]["status"] == "completed"
            if revealed:
                discussions.append(serialize_discussions(item))
            elif judgment:
                margin = serialize_discussions(item)["margin"]
                if margin:
                    margin = {"finished_at": None, "outcome": None,
                              "messages": [message for message in margin["messages"] if message["phase"] == "initial"]}
                discussions.append({"conversation": None, "margin": margin})
            else:
                discussions.append(None)
        drafts = (run.demo_comment_templates[item.position] if not judgment and item.position < len(run.demo_comment_templates) else [])
        judgments.append(serialize_judgment(judgment, drafts))
    payload = {"id": str(run.pk), "created": run.created_at.isoformat(), "total": run.total, "target": run.settings_snapshot.get("target"),
               "criteria": run.rubric_snapshot, "judgments": judgments, "settings": run.settings_snapshot,
               "metrics": run_metrics(run, items)}
    if detail:
        payload.update(items=[{"id": str(item.pk),
                               "resume": {**item.input_snapshot, "resume_text": "", "resume_html": ""} if item.format_job_id and item.format_job.status != 'completed' else item.input_snapshot,
                               "formatting": {"status": item.format_job.status, "error": item.format_job.error} if item.format_job_id else None}
                              for item in items], results=results, discussions=discussions,
                       adjustment=run.adjustment,
                       workerRunning=worker_running() if run.settings_snapshot["provider"] == "openai" else None)
    return payload
