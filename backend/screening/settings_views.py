import uuid
from django.conf import settings
from django.http import JsonResponse
from django.db import transaction
from django.db.models import F
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST
from .credentials import key_configured, save_openai_key
from .demo import create_demo_workspaces
from .views import api, body, can_manage_settings, serialize_workspace
from .models import Workspace


@sensitive_post_parameters()
@sensitive_variables()
@require_http_methods(["GET", "POST"])
@api
def local_settings(request):
    if not can_manage_settings(request):
        return JsonResponse({"error": "Key setup is available only in the local owner workspace."}, status=403)
    try:
        if request.method == "POST":
            payload = body(request)
            if set(payload) == {"demo"} and type(payload["demo"]) is bool:
                if payload["demo"] and request.session.get("demo_session", "live") == "live":
                    demo_session = str(uuid.uuid4())
                    paper_workspace = create_demo_workspaces(request.user, demo_session)
                    request.session["demo_session"] = demo_session
                    request.session["workspace_id"] = str(paper_workspace.pk)
                elif not payload["demo"]:
                    request.session["demo_session"] = "live"
                    request.session.pop("workspace_id", None)
            elif set(payload) == {"api_key"}:
                save_openai_key(payload["api_key"])
            else:
                return JsonResponse({"error": "Choose Demo on or off, or provide an API key."}, status=400)
        return JsonResponse({"apiKeyConfigured": key_configured(), "provider": settings.SCREENING_PROVIDER,
                             "model": settings.SCREENING_MODEL,
                             "demoEnabled": request.session.get("demo_session", "live") != "live"})
    except OSError:
        # Never allow a debug traceback to include a JSON key or file-write locals.
        return JsonResponse({"error": "Could not access the local key file. Check its folder permissions and try again."}, status=503)
    except ValueError:
        return JsonResponse({"error": "Enter a valid OpenAI API key beginning with sk- and without spaces."}, status=400)
    except Exception:
        return JsonResponse({"error": "Could not update local settings. Please try again."}, status=500)


@require_POST
@api
@transaction.atomic
def reset_workspace(request):
    if not can_manage_settings(request):
        return JsonResponse({"error": "Workspace reset is available only to the local owner."}, status=403)
    payload = body(request)
    workspace = request.workspace
    if set(payload) != {"workspace_id"} or payload["workspace_id"] != str(workspace.pk):
        return JsonResponse({"error": "The selected workspace changed. Reopen settings and try again."}, status=409)

    # Preserve criterion history and frozen pilot snapshots while starting a fresh rubric.
    Workspace.objects.filter(pk=workspace.pk).update(review_question="", question_version=F("question_version") + 1)
    workspace.criteria.filter(active=True).update(active=False)
    workspace.refresh_from_db()
    return JsonResponse({"workspace": serialize_workspace(workspace)})
