from django.http import Http404, JsonResponse
from django.conf import settings
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from .models import Resume, RunResume, ScreeningRun
from .routing import rank
from .runs import add_resume, create_run, save_overrides, serialize_run, submit_judgment
from .views import api, body, serialize_resume, serialize_criterion
from .fake_provider import require_fake_provider
from .providers.types import ProviderError
from . import discussions
from . import formatting
from .adjustments import save_adjustment
from .worker import retry_item
from .rubric_tests import create_test, current_test, retry_test_item, serialize_test


@require_http_methods(["GET", "POST"])
@api
def runs(request):
    if request.method == "POST":
        run, created = create_run(request.workspace, body(request))
        return JsonResponse(serialize_run(run, detail=True), status=201 if created else 200)
    saved = request.workspace.runs.all()
    if not settings.DEBUG or not settings.FAKE_PROVIDER_ENABLED:
        saved = saved.exclude(settings_snapshot__provider="fake")
    return JsonResponse({"runs": [serialize_run(run) for run in saved]})


@require_GET
@api
def run(request, run_id):
    saved = get_object_or_404(ScreeningRun, pk=run_id, workspace=request.workspace)
    return JsonResponse(serialize_run(saved, detail=True))


@require_POST
@api
def adjustment(request, run_id):
    saved = get_object_or_404(ScreeningRun, pk=run_id, workspace=request.workspace)
    if saved.settings_snapshot["provider"] == "fake":
        require_fake_provider()
    save_adjustment(saved, body(request))
    return JsonResponse({**serialize_run(saved, detail=True), "workspaceCriteria": [
        serialize_criterion(c) for c in request.workspace.criteria.filter(active=True).prefetch_related("revisions")
    ]})


@require_http_methods(["GET", "POST"])
@api
def rubric_test(request, run_id):
    saved = get_object_or_404(ScreeningRun, pk=run_id, workspace=request.workspace)
    if request.method == "POST":
        test, created = create_test(saved)
        return JsonResponse({"test": serialize_test(test)}, status=201 if created else 200)
    return JsonResponse({"test": serialize_test(current_test(saved))})


@require_POST
@api
def retry_rubric_test_item(request, run_id, item_id):
    saved = get_object_or_404(ScreeningRun, pk=run_id, workspace=request.workspace)
    test = current_test(saved)
    if not test:
        raise ValueError("Start a test for the current rubric before retrying a result.")
    retry_test_item(test, item_id)
    return JsonResponse({"test": serialize_test(test)})


@require_POST
@api
def judgment(request, run_id, item_id):
    item = get_object_or_404(RunResume.objects.select_related("run"), pk=item_id, run_id=run_id, run__workspace=request.workspace)
    if item.run.settings_snapshot["provider"] == "fake":
        require_fake_provider()
    submit_judgment(item, body(request))
    return JsonResponse(serialize_run(item.run, detail=True))


@require_POST
@api
def retry_formatting(request, run_id, item_id):
    item = get_object_or_404(RunResume.objects.select_related('run', 'resume', 'format_job'),
        pk=item_id, run_id=run_id, run__workspace=request.workspace)
    formatting.retry_pilot_job(item)
    return JsonResponse(serialize_run(item.run, detail=True))


@require_POST
@api
def retry_resume(request, run_id, item_id):
    item = get_object_or_404(RunResume.objects.select_related('run'),
        pk=item_id, run_id=run_id, run__workspace=request.workspace)
    retry_item(item.pk)
    return JsonResponse(serialize_run(item.run, detail=True))


@require_POST
@api
def overrides(request, run_id, item_id):
    item = get_object_or_404(RunResume.objects.select_related("run"), pk=item_id, run_id=run_id, run__workspace=request.workspace)
    if item.run.settings_snapshot["provider"] == "fake":
        require_fake_provider()
    save_overrides(item, body(request))
    return JsonResponse(serialize_run(item.run, detail=True))


def discussion_item(request, run_id, item_id, mode):
    if mode not in {"conversation", "margin"}:
        raise Http404
    item = get_object_or_404(RunResume.objects.select_related("run"), pk=item_id, run_id=run_id, run__workspace=request.workspace)
    if item.run.settings_snapshot["provider"] == "fake":
        require_fake_provider()
    return item


@require_POST
@api
def discussion_messages(request, run_id, item_id, mode):
    item = discussion_item(request, run_id, item_id, mode)
    try:
        discussions.send_message(item, mode, body(request))
    except ProviderError as exc:
        # Sanitized provider message only; nothing is saved, so the reviewer can resend.
        return JsonResponse({"error": str(exc)}, status=502)
    return JsonResponse(serialize_run(item.run, detail=True))


@require_POST
@api
def discussion_finish(request, run_id, item_id, mode):
    item = discussion_item(request, run_id, item_id, mode)
    discussions.finish(item, mode, body(request))
    return JsonResponse(serialize_run(item.run, detail=True))


@require_GET
@api
def candidates(request, run_id):
    """Top matches for the reviewer's description of the next resume, excluding resumes already in the run."""
    saved = get_object_or_404(ScreeningRun, pk=run_id, workspace=request.workspace)
    query = request.GET.get("q", "").strip()
    if not query or len(query) > 1000:
        raise ValueError("Describe the next resume in 1–1000 characters.")
    resumes = Resume.objects.filter(workspace=saved.workspace).exclude(pk__in=saved.items.values("resume_id"))
    return JsonResponse({"resumes": [serialize_resume(p) for p in rank(query, resumes)], "method": "keyword"})


@require_POST
@api
def items(request, run_id):
    saved = get_object_or_404(ScreeningRun, pk=run_id, workspace=request.workspace)
    if saved.settings_snapshot["provider"] == "fake":
        require_fake_provider()
    item = add_resume(saved, body(request))
    saved.refresh_from_db(fields=["total"])
    return JsonResponse({**serialize_run(saved, detail=True), "index": item.position})
