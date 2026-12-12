from pathlib import Path
from django.conf import settings
from django.http import FileResponse
from django.urls import include, path


def index(request):
    return FileResponse((Path(settings.BASE_DIR).parent / "frontend/dist/index.html").open("rb"), content_type="text/html")

urlpatterns = [path("api/", include("screening.urls")), path("", index)]
