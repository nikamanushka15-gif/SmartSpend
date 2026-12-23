"""Price Watch service: exact product+seller matching, SerpApi caching/caps, and drop alerts."""

from datetime import date, datetime, timezone
from decimal import Decimal
import html
import threading

from app.constants import CURRENCY_SYMBOLS, DEFAULT_CURRENCY
from app.services.assistant import SlidingWindowRateLimiter
from app.services.email_service import is_email_configured, send_transactional_email
from app.services.notifications import create_notification
from app.services.shopping import is_safe_http_url, search_online_products

price_watch_rate_limiter = SlidingWindowRateLimiter()


class _DailyCallCounter:
    """Thread-safe daily per-user cap counter protecting SerpApi free-tier quota."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[tuple[int, str], int] = {}

    def check_and_increment(self, user_id: int, limit: int) -> bool:
        today_iso = date.today().isoformat()
        key = (int(user_id), today_iso)
        with self._lock:
            # Prune stale date keys cleanly
            stale = [k for k in self._counts if k[1] != today_iso]
            for k in stale:
                del self._counts[k]
            cur = self._counts.get(key, 0)
            if cur >= limit:
                return False
            self._counts[key] = cur + 1
            return True

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


price_watch_daily_cap = _DailyCallCounter()


def normalize_match_key(text: str | None) -> str:
    """Normalize whitespace and case for strict product title & seller equality matching."""
    return " ".join(str(text or "").lower().split())


def find_exact_product_seller_match(products: list[dict], product_title: str, seller: str) -> dict | None:
    """
    Match strictly the SAME product title AND SAME seller (ignoring case & extra spaces).
    Never falls back to a different seller or approximate title match.
    """
    want_title = normalize_match_key(product_title)
    want_seller = normalize_match_key(seller)
    if not want_title or not want_seller:
        return None

    for item in products:
        if item.get("extracted_price") is None:
            continue
        if (
            normalize_match_key(item.get("title")) == want_title
            and normalize_match_key(item.get("seller")) == want_seller
        ):
            return item
    return None


def get_user_price_watches(db, user_id: int) -> list[dict]:
    """Return all price watches belonging strictly to user_id."""
    rows = db.execute(
        """
        SELECT id, query, product_title, seller, product_link, target_price,
               last_checked_price, last_checked_at, last_status, last_error,
               alerted_price, is_active, created_at
        FROM price_watches
        WHERE user_id = ?
        ORDER BY is_active DESC, id DESC
        """,
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _get_currency_symbol(db, user_id: int) -> str:
    row = db.execute("SELECT currency FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    code = row["currency"] if row else DEFAULT_CURRENCY
    return CURRENCY_SYMBOLS.get(code, "₹")


def _update_watch_state(
    db,
    watch_id: int,
    user_id: int,
    status: str,
    error: str = "",
    checked_price: float | None = None,
    alerted_price_action: str = "keep",
    new_alerted_price: float | None = None,
) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if alerted_price_action == "clear":
        db.execute(
            """
            UPDATE price_watches
            SET last_status = ?, last_error = ?, last_checked_price = ?,
                last_checked_at = ?, alerted_price = NULL, updated_at = datetime('now')
            WHERE id = ? AND user_id = ?
            """,
            (status, error[:240], checked_price, now_iso, watch_id, user_id),
        )
    elif alerted_price_action == "set":
        db.execute(
            """
            UPDATE price_watches
            SET last_status = ?, last_error = ?, last_checked_price = ?,
                last_checked_at = ?, alerted_price = ?, updated_at = datetime('now')
            WHERE id = ? AND user_id = ?
            """,
            (status, error[:240], checked_price, now_iso, new_alerted_price, watch_id, user_id),
        )
    else:
        db.execute(
            """
            UPDATE price_watches
            SET last_status = ?, last_error = ?, last_checked_at = ?, updated_at = datetime('now')
            WHERE id = ? AND user_id = ?
            """,
            (status, error[:240], now_iso, watch_id, user_id),
        )
    db.commit()


def check_price_watch(
    db,
    watch: dict,
    config: dict,
    user_email: str | None = None,
    user_name: str | None = None,
    is_demo: bool = False,
) -> dict:
    """
    Check a single price watch via SerpApi (reusing the 30-min online_cache).
    Alerts ONCE per drop (in-app + email when configured), matching strictly
    the same product title AND seller.
    """
    watch_id = int(watch["id"])
    user_id = int(watch["user_id"])

    if is_demo:
        return {
            "ok": False,
            "status": "demo_disabled",
            "alerted": False,
            "email_sent": False,
            "error": "Price watch API checks are disabled in demo accounts.",
        }

    api_key = (config.get("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        _update_watch_state(db, watch_id, user_id, "not_connected", "SERPAPI_API_KEY is not configured.")
        return {
            "ok": False,
            "status": "not_connected",
            "alerted": False,
            "email_sent": False,
            "error": "Not connected: SERPAPI_API_KEY is missing in environment variables.",
        }

    cache_ttl = int(config.get("SHOPPING_CACHE_TTL_SECONDS", 1800))
    search_res = search_online_products(
        query=watch["query"],
        api_key=api_key,
        sort_by="price_asc",
        cache_ttl=cache_ttl,
    )
    if not search_res.get("ok"):
        err_msg = search_res.get("error") or "Online price lookup failed."
        _update_watch_state(db, watch_id, user_id, "error", err_msg)
        return {
            "ok": False,
            "status": "error",
            "alerted": False,
            "email_sent": False,
            "error": err_msg,
        }

    match = find_exact_product_seller_match(
        search_res.get("products", []),
        watch["product_title"],
        watch["seller"],
    )
    if match is None:
        _update_watch_state(
            db,
            watch_id,
            user_id,
            "not_found",
            "Exact product and seller listing was not found in current results.",
        )
        return {
            "ok": True,
            "status": "not_found",
            "cached": bool(search_res.get("cached")),
            "alerted": False,
            "email_sent": False,
            "message": "Exact same product and seller was not found right now (no alert sent).",
        }

    current_price = float(match["extracted_price"])
    target_price = float(watch["target_price"])
    prev_alerted = watch.get("alerted_price")
    symbol = _get_currency_symbol(db, user_id)

    # Price is above target -> reset alerted_price so a future drop notifies cleanly
    if Decimal(str(current_price)) > Decimal(str(target_price)):
        _update_watch_state(
            db,
            watch_id,
            user_id,
            "above_target",
            checked_price=current_price,
            alerted_price_action="clear",
        )
        return {
            "ok": True,
            "status": "above_target",
            "current_price": current_price,
            "cached": bool(search_res.get("cached")),
            "alerted": False,
            "email_sent": False,
            "message": f"Current price ({symbol}{current_price:,.2f}) is still above your target ({symbol}{target_price:,.2f}).",
        }

    # Price is at or below target — alert ONCE per drop (strictly lower than previous alerted_price, or first drop)
    should_alert = prev_alerted is None or Decimal(str(current_price)) < Decimal(str(prev_alerted))
    alerted = False
    email_sent = False

    if should_alert:
        dedup_key = f"price_watch:{watch_id}:{current_price:.2f}"
        title = f"Price Drop: {watch['product_title'][:60]}"
        msg = (
            f"{watch['product_title']} at {watch['seller']} dropped to "
            f"{symbol}{current_price:,.2f} (your target: {symbol}{target_price:,.2f})."
        )
        inserted = create_notification(
            db,
            user_id=user_id,
            notif_type="system",
            severity="success",
            dedup_key=dedup_key,
            title=title,
            message=msg,
        )
        db.commit()
        alerted = inserted

        if inserted and user_email and is_email_configured(config):
            safe_link = is_safe_http_url(match.get("link") or watch.get("product_link"))
            plain_body = (
                f"Hi {user_name or 'there'},\n\n"
                f"Good news! A product on your SmartSpend Price Watch hit your target:\n\n"
                f"Product: {watch['product_title']}\n"
                f"Seller: {watch['seller']}\n"
                f"Current Price: {symbol}{current_price:,.2f}\n"
                f"Your Target: {symbol}{target_price:,.2f}\n"
                + (f"Link: {safe_link}\n" if safe_link else "")
                + "\n— SmartSpend"
            )
            html_link = (
                f'<p><a href="{html.escape(safe_link, quote=True)}">View listing on {html.escape(watch["seller"])}</a></p>'
                if safe_link
                else ""
            )
            html_body = (
                f"<p>Hi {html.escape(user_name or 'there')},</p>"
                f"<p>A product on your SmartSpend Price Watch dropped to your target price:</p>"
                f"<ul>"
                f"<li><strong>Product:</strong> {html.escape(watch['product_title'])}</li>"
                f"<li><strong>Seller:</strong> {html.escape(watch['seller'])}</li>"
                f"<li><strong>Current Price:</strong> {html.escape(symbol)}{current_price:,.2f}</li>"
                f"<li><strong>Your Target:</strong> {html.escape(symbol)}{target_price:,.2f}</li>"
                f"</ul>{html_link}<p>— SmartSpend</p>"
            )
            email_res = send_transactional_email(
                to_email=user_email,
                full_name=user_name or "there",
                subject=f"SmartSpend Price Drop: {watch['product_title'][:60]}",
                plain_body=plain_body,
                html_body=html_body,
                config=config,
            )
            email_sent = bool(email_res.get("ok"))

        _update_watch_state(
            db,
            watch_id,
            user_id,
            "target_reached",
            checked_price=current_price,
            alerted_price_action="set",
            new_alerted_price=current_price,
        )
    else:
        _update_watch_state(
            db,
            watch_id,
            user_id,
            "target_reached",
            checked_price=current_price,
            alerted_price_action="set",
            new_alerted_price=float(prev_alerted),
        )

    return {
        "ok": True,
        "status": "target_reached",
        "current_price": current_price,
        "cached": bool(search_res.get("cached")),
        "alerted": alerted,
        "email_sent": email_sent,
        "message": (
            f"Target reached at {symbol}{current_price:,.2f}!"
            if alerted
            else f"Still at target price ({symbol}{current_price:,.2f}) — duplicate alert suppressed."
        ),
    }


def run_daily_price_watch_checks(db, config: dict) -> dict:
    """
    Check active price watches for non-demo users, capped by PRICE_WATCH_MAX_CHECKS_PER_RUN.
    Reuses the 30-min online_cache so shared queries avoid extra SerpApi calls.
    """
    api_key = (config.get("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        return {
            "ok": False,
            "status": "not_connected",
            "checked": 0,
            "alerted": 0,
            "skipped_cap": 0,
            "errors": 0,
        }

    max_per_run = max(1, min(int(config.get("PRICE_WATCH_MAX_CHECKS_PER_RUN", 10)), 50))
    rows = db.execute(
        """
        SELECT pw.id, pw.user_id, pw.query, pw.product_title, pw.seller, pw.product_link,
               pw.target_price, pw.alerted_price, u.email AS user_email, u.full_name AS user_name
        FROM price_watches pw
        JOIN users u ON u.id = pw.user_id
        WHERE pw.is_active = 1 AND COALESCE(u.is_demo, 0) = 0
        ORDER BY (pw.last_checked_at IS NULL) DESC, pw.last_checked_at ASC, pw.id ASC
        """
    ).fetchall()

    to_check = rows[:max_per_run]
    skipped_cap = max(0, len(rows) - len(to_check))
    checked = 0
    alerted = 0
    errors = 0

    for row in to_check:
        res = check_price_watch(
            db,
            dict(row),
            config=config,
            user_email=row["user_email"],
            user_name=row["user_name"],
            is_demo=False,
        )
        checked += 1
        if res.get("alerted"):
            alerted += 1
        if not res.get("ok"):
            errors += 1

    return {
        "ok": True,
        "status": "completed",
        "checked": checked,
        "alerted": alerted,
        "skipped_cap": skipped_cap,
        "errors": errors,
    }
