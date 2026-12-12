import uuid
from django.conf import settings
from django.db import models


WORKSPACE_KINDS = [("resume", "Resume screening"), ("evidence", "Evidence screening"),
                   ("trajectory", "Trajectory screening")]


class Workspace(models.Model):
    """One owner may keep one workspace of each kind; each has its own library, rubric, and pilots."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="workspaces")
    kind = models.CharField(max_length=20, choices=WORKSPACE_KINDS, default="resume")
    demo_session = models.CharField(max_length=40, default="live")
    name = models.CharField(max_length=200, default="Resume screening")
    review_question = models.TextField(blank=True, default="")
    question_version = models.PositiveIntegerField(default=0)
    seed = models.JSONField(default=dict, blank=True)  # Seed pack version, fingerprint, and options; empty for owner workspaces.
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "kind", "demo_session"], name="unique_owner_workspace_kind_session")]


class Participant(models.Model):
    """Marks a study participant account. Participants never act as the local owner."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="participant")
    seed_version = models.CharField(max_length=40)
    seed_fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


def is_participant(user):
    return bool(user and user.is_authenticated and Participant.objects.filter(user=user).exists())


class SourceImport(models.Model):
    sha256 = models.CharField(max_length=64, unique=True)
    filename = models.CharField(max_length=255)
    original_file = models.BinaryField()  # Exact source bytes travel with database backups.
    row_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class Resume(models.Model):
    """A screened document: a resume, or in an evidence workspace a study record (title in name, abstract in resume_text)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT, null=True, blank=True, related_name="resumes")
    source_key = models.CharField(max_length=512, unique=True)
    metadata = models.JSONField(default=dict, blank=True)  # Study records: authors, year, venue, doi.
    name = models.TextField()
    resume_text = models.TextField()
    resume_html = models.TextField(default='', blank=True)
    extracted_text = models.TextField(default='')  # Original extraction stays recoverable after AI formatting.
    filename = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class ResumeFormatJob(models.Model):
    """One formatting attempt for one saved resume."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch_id = models.UUIDField()
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    resume = models.ForeignKey(Resume, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=[(s, s) for s in ('pending', 'running', 'completed', 'failed', 'interrupted')], default='pending')
    source_text = models.TextField()
    formatted_text = models.TextField(blank=True)
    model = models.CharField(max_length=200)
    prompt_version = models.CharField(max_length=100)
    provider_calls = models.JSONField(default=list)
    error_code = models.CharField(max_length=100, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['batch_id', 'resume'], name='unique_resume_format_batch_item')]


class SourceRecord(models.Model):
    source = models.ForeignKey(SourceImport, on_delete=models.PROTECT, related_name="records")
    resume = models.ForeignKey(Resume, on_delete=models.PROTECT, related_name="sources")
    row_number = models.PositiveIntegerField()
    raw = models.JSONField()  # Import provenance; never sent to screening UI.

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "row_number"], name="unique_source_row")]


class Criterion(models.Model):
    active = models.BooleanField(default=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="criteria")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class CriterionRevision(models.Model):
    criterion = models.ForeignKey(Criterion, on_delete=models.CASCADE, related_name="revisions")
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=200)
    instruction = models.TextField()
    strict = models.BooleanField(default=True)
    weight = models.CharField(max_length=6, choices=[("low", "Low"), ("medium", "Medium"), ("high", "High")], default="medium")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["version"]
        constraints = [models.UniqueConstraint(fields=["criterion", "version"], name="unique_criterion_revision")]


class ScreeningRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="runs")
    request_id = models.UUIDField()
    total = models.PositiveIntegerField()
    rubric_snapshot = models.JSONField()
    settings_snapshot = models.JSONField()
    demo_comment_templates = models.JSONField(default=list)  # Editable pre-reveal drafts, frozen for this demo pilot.
    adjustment = models.JSONField(null=True, blank=True)  # Final review copies; original screening evidence stays frozen.
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["workspace", "request_id"], name="unique_run_request")]


class RunResume(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(ScreeningRun, on_delete=models.CASCADE, related_name="items")
    resume = models.ForeignKey(Resume, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()
    input_snapshot = models.JSONField()
    format_job = models.ForeignKey(ResumeFormatJob, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["run", "position"], name="unique_run_position"),
            models.UniqueConstraint(fields=["run", "resume"], name="unique_run_resume"),
        ]


class ModelAttempt(models.Model):
    run_resume = models.ForeignKey(RunResume, on_delete=models.CASCADE, related_name="attempts")
    number = models.PositiveIntegerField(default=1)
    provider = models.CharField(max_length=40)
    status = models.CharField(max_length=20, choices=[("pending", "Pending"), ("running", "Running"), ("completed", "Completed"), ("failed", "Failed"), ("interrupted", "Interrupted")])
    result = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    request_id = models.CharField(max_length=200, blank=True)
    response_id = models.CharField(max_length=200, blank=True)
    response_model = models.CharField(max_length=200, blank=True)
    usage = models.JSONField(default=dict)
    error_code = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["run_resume", "number"], name="unique_model_attempt")]


class RubricTest(models.Model):
    """A frozen revised rubric evaluated against every frozen item in one pilot."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(ScreeningRun, on_delete=models.CASCADE, related_name="rubric_tests")
    rubric_hash = models.CharField(max_length=64)
    rubric_snapshot = models.JSONField()
    settings_snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "rubric_hash"], name="unique_run_rubric_test")]


class RubricTestAttempt(models.Model):
    test = models.ForeignKey(RubricTest, on_delete=models.CASCADE, related_name="attempts")
    run_resume = models.ForeignKey(RunResume, on_delete=models.CASCADE, related_name="rubric_test_attempts")
    number = models.PositiveIntegerField(default=1)
    provider = models.CharField(max_length=40)
    status = models.CharField(max_length=20, choices=[("pending", "Pending"), ("running", "Running"), ("completed", "Completed"), ("failed", "Failed"), ("interrupted", "Interrupted")])
    result = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True)
    error_code = models.CharField(max_length=100, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    request_id = models.CharField(max_length=200, blank=True)
    response_id = models.CharField(max_length=200, blank=True)
    response_model = models.CharField(max_length=200, blank=True)
    usage = models.JSONField(default=dict)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["test", "run_resume", "number"], name="unique_rubric_test_attempt")]


class HumanJudgment(models.Model):
    run_resume = models.OneToOneField(RunResume, on_delete=models.CASCADE, related_name="judgment")
    decision = models.CharField(max_length=10, choices=[("Include", "Include"), ("Maybe", "Maybe"), ("Exclude", "Exclude")])
    score = models.PositiveSmallIntegerField()
    notes = models.TextField(blank=True)
    initial_comments = models.JSONField(default=list)  # Frozen reviewer comments recorded before model reveal.
    criterion_judgments = models.JSONField(default=dict)
    submitted_at = models.DateTimeField(auto_now_add=True)
    revealed_at = models.DateTimeField(null=True, blank=True)
    overall_override = models.CharField(max_length=10, blank=True)
    overrides = models.JSONField(default=dict)
    feedback = models.JSONField(default=dict)
    override_version = models.PositiveIntegerField(default=0)
    overrides_updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(score__gte=1, score__lte=5), name="human_score_1_to_5")]


MODES = [("conversation", "Conversation"), ("margin", "Margin")]
OUTCOMES = [("reviewer_changed", "I changed my mind"), ("model_conceded", "The model conceded"),
            ("reconciled", "Reconciled"), ("dissent", "Dissent on record")]


class Discussion(models.Model):
    """Post-reveal debate in which the model defends its saved judgment; one per resume and mode."""
    run_resume = models.ForeignKey(RunResume, on_delete=models.CASCADE, related_name="discussions")
    mode = models.CharField(max_length=20, choices=MODES, default="conversation")
    prompt_version = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # Recorded when the reviewer finishes the debate; the whole conversation travels with it.
    outcome = models.CharField(max_length=30, blank=True, choices=OUTCOMES)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run_resume", "mode"], name="unique_discussion_mode")]


class DiscussionMessage(models.Model):
    discussion = models.ForeignKey(Discussion, on_delete=models.CASCADE, related_name="messages")
    position = models.PositiveIntegerField()
    role = models.CharField(max_length=20, choices=[("reviewer", "Reviewer"), ("model", "Model")])
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    prompt_version = models.CharField(max_length=100, blank=True)  # Model replies only; blank before v3.
    # Reviewer: the passages objected to. Model: passages cited as support, stored as returned.
    points = models.JSONField(default=list)  # Model replies from v5: [{"claim", "quote"}]; content holds them as bullets.
    understand_reply = models.JSONField(default=dict, blank=True)  # Shared Rubric/Understand response form and claim-to-citation links (legacy field name).
    thread = models.PositiveIntegerField(default=1)  # Margin note number; replies continue an existing note.
    quotes = models.JSONField(default=list)
    criterion_ids = models.JSONField(default=list)  # Frozen rubric definitions selected for this objection.
    response_id = models.CharField(max_length=200, blank=True)
    response_model = models.CharField(max_length=200, blank=True)
    usage = models.JSONField(default=dict)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["discussion", "position"], name="unique_discussion_position")]


STUDY_CALL_STATUSES = [("completed", "Completed"), ("failed", "Failed"), ("uncertain", "Uncertain"), ("interrupted", "Interrupted")]


class LLMCall(models.Model):
    """Append-only record of one provider request and its raw response.

    Ids are plain values rather than foreign keys, so deleting a pilot never removes or blocks its history.
    `status` describes the transport: a completed call can still fail local validation, which the linked
    attempt records; the rejected output itself is kept here.
    """
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    source = models.CharField(max_length=80)  # e.g. screening, rubric_test, discussion:conversation, formatting.
    user_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    workspace_id = models.CharField(max_length=36, blank=True)
    run_id = models.CharField(max_length=36, blank=True)
    run_resume_id = models.CharField(max_length=36, blank=True)
    ref = models.JSONField(default=dict, blank=True)  # Caller-specific ids, such as attempt number or discussion id.
    app_version = models.CharField(max_length=80, blank=True)
    requested_model = models.CharField(max_length=200, blank=True)
    request = models.JSONField()  # Exact Responses API payload; the API key travels only in a header and is never stored.
    response = models.JSONField(null=True, blank=True)  # Full parsed provider response or error body.
    response_text = models.TextField(blank=True)  # Raw body when it was not valid JSON.
    status = models.CharField(max_length=20, choices=STUDY_CALL_STATUSES)
    error_code = models.CharField(max_length=80, blank=True)
    error = models.TextField(blank=True)  # Locally generated message only.
    request_id = models.CharField(max_length=200, blank=True)
    response_id = models.CharField(max_length=200, blank=True)
    usage = models.JSONField(default=dict, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]


class RequestLog(models.Model):
    """Append-only record of one state-changing API request, so overwritten edits stay recoverable."""
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    user_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    session = models.CharField(max_length=16, blank=True)  # Short hash of the session key; groups one sitting.
    workspace_id = models.CharField(max_length=36, blank=True)
    app_version = models.CharField(max_length=80, blank=True)
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=500)
    query = models.JSONField(default=dict, blank=True)
    body = models.JSONField(null=True, blank=True)  # Secrets such as passwords and API keys are redacted.
    files = models.JSONField(default=list, blank=True)  # Uploaded file names and sizes only; bytes live in SourceImport.
    status_code = models.PositiveSmallIntegerField()
    response = models.JSONField(null=True, blank=True)
    response_truncated = models.BooleanField(default=False)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]


class InteractionEvent(models.Model):
    """Append-only browser interaction that never reaches a saving endpoint, such as viewing a source or opening a panel.

    `client_at` is the browser clock; `seq` orders events within one page load (`page_id`) even if clocks drift.
    """
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    client_at = models.DateTimeField(null=True, blank=True)
    page_id = models.CharField(max_length=64)
    seq = models.PositiveIntegerField()
    type = models.CharField(max_length=80)
    user_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    session = models.CharField(max_length=16, blank=True)
    workspace_id = models.CharField(max_length=36, blank=True)
    app_version = models.CharField(max_length=80, blank=True)
    run_id = models.CharField(max_length=36, blank=True)
    run_resume_id = models.CharField(max_length=36, blank=True)
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["received_at", "id"]


class CriteriaDraft(models.Model):
    """Original generated proposal and explicit acceptance, retained independently of rubric edits."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    question = models.TextField()
    question_version = models.PositiveIntegerField()
    prompt_version = models.CharField(max_length=100)
    instructions = models.TextField()
    proposal = models.JSONField()
    provider_metadata = models.JSONField(default=dict)
    criteria_baseline = models.JSONField(default=list)
    accepted_criteria = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)


class PublicCounter(models.Model):
    """Durable, conservative reservations; failed external calls still count."""
    key = models.CharField(max_length=100, primary_key=True)
    count = models.PositiveIntegerField(default=0)
