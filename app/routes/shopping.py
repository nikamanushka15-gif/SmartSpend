"""Smart Shopping routes: Leaflet/Overpass nearby shops & SerpApi online comparison."""

import hmac
import math
from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from app.db import get_db
from app.security import login_required, parse_positive_amount
from app.services.email_service import is_email_configured
from app.services.price_watch import (
    check_price_watch,
    get_user_price_watches,
    price_watch_daily_cap,
    price_watch_rate_limiter,
    run_daily_price_watch_checks,
)
from app.services.shopping import (
    SUGGESTED_QUERIES,
    is_safe_http_url,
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
        email_connected=is_email_configured(current_app.config),
        price_watches=get_user_price_watches(get_db(), g.user["id"]),
        is_demo=is_demo,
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


@bp.route("/shopping/watches/add", methods=["POST"])
@login_required
def add_watch():
    if bool(g.user["is_demo"]):
        flash("Price Watch is disabled in demo accounts to protect paid API quotas.", "warning")
        return redirect(url_for("shopping.index") + "#price-watch-section")

    query = request.form.get("query", "").strip()[:80]
    product_title = request.form.get("product_title", "").strip()[:200]
    seller = request.form.get("seller", "").strip()[:100]
    product_link = is_safe_http_url(request.form.get("product_link", ""))
    target_price = parse_positive_amount(request.form.get("target_price", ""))

    errors = []
    if len(query) < 2:
        errors.append("Search query must be at least 2 characters.")
    if len(product_title) < 2:
        errors.append("Exact product title is required so alerts match only the same item.")
    if len(seller) < 2:
        errors.append("Exact seller name is required so alerts match only the same seller.")
    if target_price is None:
        errors.append("Target price must be a valid positive number.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("shopping.index") + "#price-watch-section")

    db = get_db()
    db.execute(
        """
        INSERT INTO price_watches (user_id, query, product_title, seller, product_link, target_price)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (g.user["id"], query, product_title, seller, product_link, target_price),
    )
    db.commit()
    flash(f"Price watch added for \"{product_title[:60]}\" at {seller}.", "success")
    return redirect(url_for("shopping.index") + "#price-watch-section")


@bp.route("/shopping/watches/<int:watch_id>/check", methods=["POST"])
@login_required
def check_watch_now(watch_id: int):
    if bool(g.user["is_demo"]):
        flash("Price watch API checks are disabled in demo accounts.", "warning")
        return redirect(url_for("shopping.index") + "#price-watch-section")

    db = get_db()
    user_id = g.user["id"]
    row = db.execute("SELECT * FROM price_watches WHERE id = ? AND user_id = ?", (watch_id, user_id)).fetchone()
    if row is None:
        flash("Price watch not found.", "error")
        return redirect(url_for("shopping.index") + "#price-watch-section")

    rate_limit = int(current_app.config.get("PRICE_WATCH_RATE_LIMIT_PER_MIN", 4))
    allowed, retry_after = price_watch_rate_limiter.check(user_id, limit=rate_limit, window_seconds=60)
    if not allowed:
        flash(f"Too many price checks. Please wait {retry_after}s and try again.", "warning")
        return redirect(url_for("shopping.index") + "#price-watch-section")

    daily_limit = int(current_app.config.get("PRICE_WATCH_DAILY_USER_CAP", 10))
    if not price_watch_daily_cap.check_and_increment(user_id, limit=daily_limit):
        flash(f"Daily manual price-check cap ({daily_limit}/day) reached to protect SerpApi quota.", "warning")
        return redirect(url_for("shopping.index") + "#price-watch-section")

    result = check_price_watch(
        db,
        dict(row),
        config=current_app.config,
        user_email=g.user["email"],
        user_name=g.user["full_name"],
        is_demo=False,
    )
    if result.get("ok"):
        tone = "success" if result.get("alerted") else "info"
        msg = result.get("message") or "Price checked."
        if result.get("email_sent"):
            msg += " Alert email sent."
        flash(msg, tone)
    else:
        tone = "warning" if result.get("status") == "not_connected" else "error"
        flash(result.get("error") or "Price check failed.", tone)
    return redirect(url_for("shopping.index") + "#price-watch-section")


@bp.route("/shopping/watches/<int:watch_id>/toggle", methods=["POST"])
@login_required
def toggle_watch(watch_id: int):
    db = get_db()
    row = db.execute(
        "SELECT id, is_active FROM price_watches WHERE id = ? AND user_id = ?",
        (watch_id, g.user["id"]),
    ).fetchone()
    if row is None:
        flash("Price watch not found.", "error")
        return redirect(url_for("shopping.index") + "#price-watch-section")
    new_active = 0 if row["is_active"] else 1
    db.execute(
        "UPDATE price_watches SET is_active = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
        (new_active, watch_id, g.user["id"]),
    )
    db.commit()
    flash("Price watch resumed." if new_active else "Price watch paused.", "info")
    return redirect(url_for("shopping.index") + "#price-watch-section")


@bp.route("/shopping/watches/<int:watch_id>/delete", methods=["POST"])
@login_required
def delete_watch(watch_id: int):
    db = get_db()
    cur = db.execute("DELETE FROM price_watches WHERE id = ? AND user_id = ?", (watch_id, g.user["id"]))
    db.commit()
    flash("Price watch removed." if cur.rowcount else "Price watch not found.", "success" if cur.rowcount else "error")
    return redirect(url_for("shopping.index") + "#price-watch-section")


@bp.route("/api/cron/price-watches", methods=["POST"])
def cron_check_price_watches():
    """Secret-protected endpoint for scheduled daily price-watch checks (CSRF-exempt)."""
    configured_secret = (current_app.config.get("PRICE_WATCH_CRON_SECRET") or "").strip()
    if not configured_secret:
        return jsonify({"ok": False, "error": "PRICE_WATCH_CRON_SECRET is not configured."}), 403

    provided = (request.headers.get("X-Cron-Secret") or "").strip()
    if not provided:
        auth_header = (request.headers.get("Authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()

    if not provided or not hmac.compare_digest(provided, configured_secret):
        return jsonify({"ok": False, "error": "Invalid cron secret."}), 403

    summary = run_daily_price_watch_checks(get_db(), current_app.config)
    return jsonify(summary), (200 if summary.get("ok") else 503)
