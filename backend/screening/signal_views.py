"""Local development endpoints. Sample inputs never write to pilot persistence."""
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_http_methods
from .providers import openai
from .providers.types import ProviderError
from .signal_classifier import classifier_config, classify, preview_input
from . import signal_refinement
from .models import is_participant
from .views import api, body, direct_local_request


@sensitive_variables()
@require_http_methods(["GET", "POST"])
@api
def signal_testing(request):
    if not settings.DEBUG or not direct_local_request(request):
        return JsonResponse({"error": "Signal testing is available only in local development."}, status=403)
    data = body(request) if request.method == "POST" else request.GET
    return respond(request, data, data.get("mode", "classification"))


@sensitive_variables()
@require_http_methods(["GET", "POST"])
@api
def rubric_refinement(request):
    data = body(request) if request.method == "POST" else request.GET
    return respond(request, data, "refinement")


def respond(request, data, mode):
    if mode not in ("classification", "refinement"):
        raise ValueError("Unknown signal testing mode.")
    refinement = mode == "refinement"
    # Participants use refinement through Generate suggestion in rubric review; the classifier stays owner-only.
    if not refinement and is_participant(request.user):
        return JsonResponse({"error": "Signal testing is available only in local development."}, status=403)
    config = signal_refinement.refinement_config() if refinement else classifier_config()
    if request.method == "GET":
        ready = False
        reason = "Configure the OpenAI provider to run signal testing."
        if config["provider"] == "openai":
            try:
                # Validate configured key presence only; never expose it or send a provider request.
                openai.api_key()
                ready, reason = True, ""
            except ProviderError as exc:
                reason = str(exc)
            except OSError:
                reason = "Could not access the project credential file."
        return JsonResponse({**config, "ready": ready, "unavailable_reason": reason})
    if data.get("refinement_signature" if refinement else "classifier_signature") != config["signature"]:
        return JsonResponse({"error": "Model or prompt settings changed. Reload settings before running again."}, status=409)
    if data.get("action") == "preview":
        return JsonResponse((signal_refinement.preview_input if refinement else preview_input)(data.get("input"), config))
    if refinement:
        if data.get("action") != "refine":
            raise ValueError("Unknown refinement action.")
        return JsonResponse(signal_refinement.refine(data.get("input"), config))
    if data.get("action", "classify") != "classify":
        raise ValueError("Unknown signal action.")
    return JsonResponse(classify(data.get("input"), config))
