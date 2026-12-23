"""Smart Shopping routes: Leaflet/Overpass nearby shops & SerpApi online comparison."""

import math
from flask import Blueprint, current_app, g, jsonify, render_template, request

from app.security import login_required
from app.services.shopping import (
    SUGGESTED_QUERIES,
    nearby_rate_limiter,
    online_rate_limiter,
    search_nearby_stores,
    search_online_products,
)

bp = Blueprint("shopping", __name__)


def _rate_limit_response(limit: int, retry_after: int, label: str):
    resp = jsonify(
        {
            "ok": False,
            "error": f"Too many {label} searches (limit: {limit}/minute). Please wait {retry_after}s and try again.",
            "retry_after": retry_after,
        }
    )
    resp.status_code = 429
    resp.headers["Retry-After"] = str(retry_after)
    return resp


@bp.route("/shopping")
@login_required
def index():
    is_demo = bool(g.user["is_demo"])
    serpapi_connected = bool((current_app.config.get("SERPAPI_API_KEY") or "").strip()) and not is_demo
    rate_limit = int(current_app.config.get("SHOPPING_RATE_LIMIT_PER_MIN", 6))
    online_cache_min = max(1, int(current_app.config.get("SHOPPING_CACHE_TTL_SECONDS", 1800)) // 60)
    nearby_cache_min = max(1, int(current_app.config.get("OVERPASS_CACHE_TTL_SECONDS", 900)) // 60)

    return render_template(
        "shopping/index.html",
        active_nav="shopping",
        page_title="Smart Shopping",
        page_subtitle="Compare nearby OpenStreetMap shops and online India shopping platforms",
        serpapi_connected=serpapi_connected,
        suggested_queries=SUGGESTED_QUERIES,
        rate_limit=rate_limit,
        online_cache_min=online_cache_min,
        nearby_cache_min=nearby_cache_min,
    )


@bp.route("/api/shopping/nearby", methods=["POST"])
@login_required
def api_nearby():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query") or "").strip()
    sort_by = str(payload.get("sort") or "nearest").strip().lower()
    if sort_by not in ("nearest", "name"):
        sort_by = "nearest"

    if len(query) < 2 or len(query) > 60:
        return jsonify({"ok": False, "error": "Enter a search term between 2 and 60 characters."}), 400

    try:
        lat = float(payload.get("lat"))
        lon = float(payload.get("lon"))
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Valid latitude (-90 to 90) and longitude (-180 to 180) are required."}), 400

    try:
        radius_m = int(payload.get("radius_m", 2000))
    except (TypeError, ValueError):
        radius_m = 2000
    radius_m = max(500, min(radius_m, 5000))

    limit = int(current_app.config.get("SHOPPING_RATE_LIMIT_PER_MIN", 6))
    allowed, retry_after = nearby_rate_limiter.check(g.user["id"], limit=limit, window_seconds=60)
    if not allowed:
        return _rate_limit_response(limit, retry_after, "nearby shop")

    result = search_nearby_stores(
        query=query,
        lat=lat,
        lon=lon,
        radius_m=radius_m,
        sort_by=sort_by,
        overpass_urls=current_app.config.get("OVERPASS_API_URLS"),
        user_agent=current_app.config.get(
            "OVERPASS_USER_AGENT",
            "SmartSpend/1.0 (+https://github.com/smartspend; personal-finance-app)",
        ),
        timeout_seconds=int(current_app.config.get("OVERPASS_TIMEOUT_SECONDS", 8)),
        result_limit=20,
        retries_per_endpoint=1,
        cache_ttl=int(current_app.config.get("OVERPASS_CACHE_TTL_SECONDS", 900)),
    )
    return jsonify(result), (200 if result["ok"] else 502)


@bp.route("/api/shopping/online", methods=["POST"])
@login_required
def api_online():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query") or "").strip()
    sort_by = str(payload.get("sort") or "price_asc").strip().lower()
    if sort_by not in ("price_asc", "rating_desc", "source_asc"):
        sort_by = "price_asc"

    if len(query) < 2 or len(query) > 80:
        return jsonify({"ok": False, "error": "Enter a search term between 2 and 80 characters."}), 400

    if bool(g.user["is_demo"]):
        return (
            jsonify(
                {
                    "ok": False,
                    "connected": False,
                    "status": "demo_disabled",
                    "error": "Online comparison (SerpApi) is disabled in demo accounts to protect paid API quotas.",
                    "products": [],
                    "cached": False,
                }
            ),
            200,
        )

    api_key = (current_app.config.get("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        # Return honest 'not_connected' status immediately without burning rate limit
        result = search_online_products(query=query, api_key="", sort_by=sort_by)
        return jsonify(result), 200

    limit = int(current_app.config.get("SHOPPING_RATE_LIMIT_PER_MIN", 6))
    allowed, retry_after = online_rate_limiter.check(g.user["id"], limit=limit, window_seconds=60)
    if not allowed:
        return _rate_limit_response(limit, retry_after, "online shopping")

    result = search_online_products(
        query=query,
        api_key=api_key,
        sort_by=sort_by,
        cache_ttl=int(current_app.config.get("SHOPPING_CACHE_TTL_SECONDS", 1800)),
    )
    return jsonify(result), (200 if result["ok"] else 502)
