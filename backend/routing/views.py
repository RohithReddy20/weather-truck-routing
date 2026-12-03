from __future__ import annotations

import logging
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpRequest, JsonResponse
from django.views import defaults
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.views import exception_handler as drf_exception_handler

from .clients import geocoding
from .clients.http import UpstreamError
from .serializers import AnalyzeRequestSerializer, GeocodeQuerySerializer
from .services import AnalysisError, analyze

logger = logging.getLogger(__name__)


def api_exception_handler(exc, context):
    """DRF errors (malformed JSON, 405, ...) use the same ``{"error": ...}`` shape."""
    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict) and "detail" in response.data:
        response.data = {"error": str(response.data["detail"])}
    return response


def _validation_error(errors) -> Response:
    first_field, messages = next(iter(errors.items()))
    message = messages[0] if isinstance(messages, list) and messages else str(messages)
    return Response({"error": f"{first_field}: {message}", "field": first_field, "details": errors}, status=400)


class HealthView(APIView):
    def get(self, request: Request) -> Response:
        return Response({"status": "ok"})


class GeocodeView(APIView):
    def get(self, request: Request) -> Response:
        serializer = GeocodeQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return _validation_error(serializer.errors)
        try:
            results = geocoding.geocode(serializer.validated_data["q"], serializer.validated_data["limit"])
        except (UpstreamError, KeyError, TypeError, ValueError) as exc:
            logger.warning("Geocoding failed: %s", exc)
            return Response({"error": "Geocoding service is temporarily unavailable."}, status=502)
        return Response({"results": results})


class AnalyzeRoutesView(APIView):
    def post(self, request: Request) -> Response:
        serializer = AnalyzeRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return _validation_error(serializer.errors)
        try:
            result = analyze(serializer.to_params())
        except AnalysisError as exc:
            body = {"error": exc.message}
            if exc.field:
                body["field"] = exc.field
            return Response(body, status=exc.status_code)
        except UpstreamError as exc:
            logger.exception("Upstream failure during analysis")
            return Response({"error": f"Upstream service failure: {exc}"}, status=502)
        except Exception:  # never leak an HTML 500 to API clients
            logger.exception("Unexpected error during route analysis")
            return Response({"error": "Unexpected server error while analyzing routes."}, status=500)
        return Response(result)


def spa_index(request: HttpRequest):
    """Serve the built React app (frontend/dist/index.html) for client-side routes."""
    index = Path(settings.FRONTEND_DIST_DIR) / "index.html"
    if not index.is_file():
        raise Http404("Frontend build not found. Run `npm run build` in frontend/ or use the Vite dev server.")
    response = FileResponse(index.open("rb"), content_type="text/html")
    response["Cache-Control"] = "no-cache"
    return response


def not_found(request: HttpRequest, exception=None):
    """``handler404``: API clients get the JSON error shape; other paths keep Django's page."""
    if request.path.startswith("/api/"):
        return JsonResponse({"error": "Not found."}, status=404)
    return defaults.page_not_found(request, exception)


def server_error(request: HttpRequest):
    """``handler500``: API clients get the JSON error shape; other paths keep Django's page."""
    if request.path.startswith("/api/"):
        return JsonResponse({"error": "Unexpected server error."}, status=500)
    return defaults.server_error(request)
