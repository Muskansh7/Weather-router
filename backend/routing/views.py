"""JSON API endpoints."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import planner
from .services import geocode
from .services.http import ProviderError

log = logging.getLogger(__name__)
MAX_LOAD_LBS = 80_000


def _error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


def _body(request: HttpRequest) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError as exc:
        raise ValueError("Request body must be JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object")
    return data


def _parse_departure(value) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("departure must be an ISO-8601 date-time") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if dt < now - timedelta(hours=2):
        raise ValueError("Departure time is in the past.")
    if dt > now + timedelta(days=15):
        raise ValueError("Departure must be within the next 15 days (forecast horizon).")
    return dt


@require_GET
def health(request):
    return JsonResponse({
        "ok": True,
        "mode": settings.PROVIDER_MODE,
        "routing": "openrouteservice-hgv" if settings.ORS_API_KEY else "osrm-car",
        "weather": "open-meteo → met-norway" + (" → openweather" if settings.OPENWEATHER_API_KEY else ""),
        "geocoding": ("ors-pelias + " if settings.ORS_API_KEY else "") + "open-meteo",
    })


@require_GET
def geocode_view(request):
    q = request.GET.get("q", "")
    try:
        return JsonResponse({"results": geocode.search(q, 6)})
    except ProviderError as exc:
        return _error(str(exc), exc.status)


@csrf_exempt
@require_POST
def plan_view(request):
    try:
        data = _body(request)
        if not data.get("origin") or not data.get("destination"):
            raise ValueError("origin and destination are required")
        load = float(data.get("load_lbs", 0))
        if not 0 <= load <= MAX_LOAD_LBS:
            raise ValueError(f"load_lbs must be between 0 and {MAX_LOAD_LBS:,}")
        req = planner.PlanRequest(
            origin=data["origin"],
            destination=data["destination"],
            departure=_parse_departure(data.get("departure")),
            load_lbs=load,
            interval_mi=int(data.get("interval_mi", 25)),
            hos_enabled=bool(data.get("hos_enabled", True)),
        )
        return JsonResponse(planner.plan(req))
    except ValueError as exc:
        return _error(str(exc), 400)
    except ProviderError as exc:
        return _error(str(exc), exc.status if 400 <= exc.status < 600 else 502)
    except Exception:  # pragma: no cover - last-resort guard
        log.exception("plan failed")
        return _error("Something went wrong planning this trip.", 500)


@csrf_exempt
@require_POST
def heatmap_view(request):
    try:
        data = _body(request)
        lines = data.get("lines") or []
        if not isinstance(lines, list) or len(lines) > 5:
            raise ValueError("lines must be a list of up to 5 polylines")
        lines = [l[:: max(1, len(l) // 400)] + [l[-1]] for l in lines if isinstance(l, list) and len(l) >= 2]
        load = float(data.get("load_lbs", 0))
        return JsonResponse(planner.heatmap(lines, load))
    except ValueError as exc:
        return _error(str(exc), 400)
    except ProviderError as exc:
        return _error(str(exc), 502)
    except Exception:  # pragma: no cover
        log.exception("heatmap failed")
        return _error("Couldn't build the weather heatmap.", 500)
