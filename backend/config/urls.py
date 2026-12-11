from django.urls import include, path
from screening.views import root

urlpatterns = [path("", root), path("api/", include("screening.urls"))]
