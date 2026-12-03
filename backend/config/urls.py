from django.urls import include, path, re_path

from routing.views import spa_index

urlpatterns = [
    path("api/", include("routing.urls")),
    # Single-service deployments: everything that is not /api/ falls back to the SPA.
    re_path(r"^(?!api/).*$", spa_index, name="spa"),
]
