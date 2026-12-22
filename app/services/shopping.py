"""Smart Shopping backend service: OpenStreetMap Overpass API + SerpApi Google Shopping (India)."""

import logging
import math
import re
import threading
import time
from urllib.parse import quote, urlparse

import requests

from app.services.assistant import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)

SERPAPI_ENDPOINT = "https://serpapi.com/search.json"

GROCERY_TAGS: list[tuple[str, str]] = [
    ("shop", "greengrocer"),
    ("shop", "supermarket"),
    ("shop", "convenience"),
    ("shop", "general"),
    ("amenity", "marketplace"),
]

# Map common student/user shopping queries to relevant OpenStreetMap tags
CATEGORY_TAG_MAP: dict[str, list[tuple[str, str]]] = {
    "coffee": [("amenity", "cafe"), ("shop", "coffee")],
    "tea": [("amenity", "cafe"), ("shop", "tea")],
    "groceries": GROCERY_TAGS,
    "grocery": GROCERY_TAGS,
    "vegetables": GROCERY_TAGS,
    "vegetable": GROCERY_TAGS,
    "veggies": GROCERY_TAGS,
    "produce": GROCERY_TAGS,
    "sabzi": GROCERY_TAGS,
    "fruits": GROCERY_TAGS,
    "notebooks": [("shop", "stationery"), ("shop", "books")],
    "stationery": [("shop", "stationery"), ("shop", "books"), ("shop", "copyshop")],
    "books": [("shop", "books"), ("shop", "stationery")],
    "clothes": [("shop", "clothes"), ("shop", "department_store")],
    "clothing": [("shop", "clothes"), ("shop", "department_store")],
    "shoes": [("shop", "shoes")],
    "electronics": [("shop", "electronics"), ("shop", "computer"), ("shop", "mobile_phone")],
    "laptop": [("shop", "computer"), ("shop", "electronics")],
    "headphones": [("shop", "electronics"), ("shop", "mobile_phone")],
    "personal care": [("shop", "chemist"), ("amenity", "pharmacy"), ("shop", "cosmetics"), ("shop", "perfumery")],
    "medicine": [("amenity", "pharmacy"), ("shop", "chemist")],
    "pharmacy": [("amenity", "pharmacy"), ("shop", "chemist")],
}

SUGGESTED_QUERIES = [
    "Coffee",
    "Groceries",
    "Notebooks",
    "Stationery",
    "Clothes",
    "Shoes",
    "Electronics",
    "Personal care",
]


class TTLCache:
    """Thread-safe bounded in-memory cache with expiration to respect API quotas."""

    def __init__(self, max_entries: int = 200) -> None:
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, object]] = {}
        self._max_entries = max_entries

    def get(self, key: str):
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if not entry:
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                return None
            return value

    def set(self, key: str, value: object, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + ttl_seconds
        with self._lock:
            # Evict oldest expiry if bounded size is reached
            if len(self._store) >= self._max_entries:
                oldest_key = min(self._store, key=lambda k: self._store[k][0])
                del self._store[oldest_key]
            self._store[key] = (expires_at, value)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


nearby_cache = TTLCache(max_entries=200)
online_cache = TTLCache(max_entries=200)
nearby_rate_limiter = SlidingWindowRateLimiter()
online_rate_limiter = SlidingWindowRateLimiter()


def is_safe_http_url(url: str | None) -> str:
    """Allow only absolute http/https URLs to block javascript:/data: XSS vectors."""
    if not url:
        return ""
    candidate = str(url).strip()
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return ""
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return candidate
    return ""


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute exact great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


def _format_distance(km: float) -> str:
    if km < 1:
        return f"{int(round(km * 1000))} m"
    return f"{km:.2f} km"


def _escape_overpass_regex(text: str) -> str:
    """Strictly allow only safe alphanumeric/space characters in Overpass regex matching."""
    cleaned = re.sub(r"[^A-Za-z0-9\s\-]", "", text).strip()[:40]
    return re.escape(cleaned)


DEFAULT_OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)


def parse_overpass_urls(raw_urls: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Parse a comma-separated string or sequence of Overpass API endpoints safely."""
    if not raw_urls:
        return list(DEFAULT_OVERPASS_URLS)
    items = raw_urls.split(",") if isinstance(raw_urls, str) else list(raw_urls)
    cleaned = [is_safe_http_url(str(u).strip()) for u in items]
    valid = [u for u in cleaned if u]
    return valid or list(DEFAULT_OVERPASS_URLS)


def _build_overpass_query(query: str, lat: float, lon: float, radius_m: int, timeout_s: int = 8, limit: int = 20) -> str:
    """Build a lightweight, policy-friendly Overpass QL query with explicit timeout and limit."""
    key = query.lower().strip()
    tag_pairs = CATEGORY_TAG_MAP.get(key)
    ql_timeout = max(5, min(int(timeout_s), 20))
    ql_limit = max(5, min(int(limit), 25))

    lines = [f"[out:json][timeout:{ql_timeout}];", "("]
    if tag_pairs:
        for tag_k, tag_v in tag_pairs:
            # Explicit node + way selectors work consistently across all Overpass mirrors
            lines.append(f'  node(around:{radius_m},{lat:.5f},{lon:.5f})["{tag_k}"="{tag_v}"];')
            lines.append(f'  way(around:{radius_m},{lat:.5f},{lon:.5f})["{tag_k}"="{tag_v}"];')
    else:
        safe_name = _escape_overpass_regex(query)
        if safe_name:
            lines.append(f'  node(around:{radius_m},{lat:.5f},{lon:.5f})["shop"]["name"~"{safe_name}",i];')
            lines.append(f'  way(around:{radius_m},{lat:.5f},{lon:.5f})["shop"]["name"~"{safe_name}",i];')
            lines.append(f'  node(around:{radius_m},{lat:.5f},{lon:.5f})["amenity"="cafe"]["name"~"{safe_name}",i];')
            lines.append(f'  way(around:{radius_m},{lat:.5f},{lon:.5f})["amenity"="cafe"]["name"~"{safe_name}",i];')
        else:
            lines.append(f'  node(around:{radius_m},{lat:.5f},{lon:.5f})["shop"];')
            lines.append(f'  way(around:{radius_m},{lat:.5f},{lon:.5f})["shop"];')
    lines.extend([");", f"out center {ql_limit};"])
    return "\n".join(lines)


def _format_osm_address(tags: dict) -> str:
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
        tags.get("addr:city") or tags.get("addr:town"),
        tags.get("addr:postcode"),
    ]
    joined = ", ".join(str(p).strip() for p in parts if p and str(p).strip())
    if joined:
        return joined
    if tags.get("addr:full"):
        return str(tags["addr:full"]).strip()
    return "Address unavailable"


def search_nearby_stores(
    query: str,
    lat: float,
    lon: float,
    radius_m: int = 2000,
    sort_by: str = "nearest",
    overpass_url: str | None = None,
    overpass_urls: list[str] | str | None = None,
    user_agent: str = "SmartSpend/1.0 (+https://github.com/smartspend; personal-finance-app)",
    timeout_seconds: int = 8,
    result_limit: int = 20,
    retries_per_endpoint: int = 1,
    retry_delay_seconds: float = 0.4,
    cache_ttl: int = 900,
) -> dict:
    """
    Fetch nearby physical stores from OpenStreetMap Overpass API with:
    - Proper SmartSpend User-Agent header
    - Request timeout, small radius, and small result limit
    - Retry once on failure, then fall back to backup Overpass mirrors
    - Detailed backend logging of HTTP status & exception type (NEVER user coordinates!)
    - Short TTL cache & honest 'unavailable' labels for ratings & prices
    """
    endpoints = parse_overpass_urls(overpass_urls if overpass_urls is not None else overpass_url)
    norm_q = query.strip().lower()
    # Round coordinates to 3 decimals (~110m) so small GPS jitter hits cache cleanly
    cache_key = f"osm:{norm_q}:{lat:.3f}:{lon:.3f}:{radius_m}:{result_limit}"
    cached_entry = nearby_cache.get(cache_key)
    from_cache = cached_entry is not None

    if not from_cache:
        ql = _build_overpass_query(query, lat, lon, radius_m, timeout_s=timeout_seconds, limit=result_limit)
        payload = None
        used_endpoint = endpoints[0]
        last_status = None

        for endpoint in endpoints:
            for attempt in range(retries_per_endpoint + 1):
                try:
                    resp = requests.post(
                        endpoint,
                        data={"data": ql},
                        headers={"User-Agent": user_agent, "Accept": "application/json"},
                        timeout=timeout_seconds,
                    )
                    last_status = resp.status_code
                    if resp.status_code != 200:
                        logger.warning(
                            "Overpass mirror %s returned HTTP %s (attempt %d/%d)",
                            endpoint,
                            resp.status_code,
                            attempt + 1,
                            retries_per_endpoint + 1,
                        )
                    else:
                        # Some Overpass mirrors return HTTP 200 with an HTML/XML runtime error page!
                        try:
                            candidate = resp.json()
                        except ValueError as json_exc:
                            logger.warning(
                                "Overpass mirror %s returned non-JSON body (HTTP 200, Content-Type=%s, %s, attempt %d/%d)",
                                endpoint,
                                resp.headers.get("Content-Type", "unknown"),
                                type(json_exc).__name__,
                                attempt + 1,
                                retries_per_endpoint + 1,
                            )
                        else:
                            if isinstance(candidate, dict) and "elements" in candidate:
                                payload = candidate
                                used_endpoint = endpoint
                                break
                            logger.warning(
                                "Overpass mirror %s returned JSON missing 'elements' (attempt %d/%d)",
                                endpoint,
                                attempt + 1,
                                retries_per_endpoint + 1,
                            )
                except requests.RequestException as exc:
                    # Log exception class ONLY — never log query text or user coordinates
                    logger.warning(
                        "Overpass mirror %s request failed with %s (attempt %d/%d)",
                        endpoint,
                        type(exc).__name__,
                        attempt + 1,
                        retries_per_endpoint + 1,
                    )
                except Exception as exc:
                    logger.warning(
                        "Overpass mirror %s unexpected error %s (attempt %d/%d)",
                        endpoint,
                        type(exc).__name__,
                        attempt + 1,
                        retries_per_endpoint + 1,
                    )

                if attempt < retries_per_endpoint and retry_delay_seconds > 0:
                    time.sleep(retry_delay_seconds)

            if payload is not None:
                break

        if payload is None:
            logger.error("All %d Overpass API mirror(s) failed (last HTTP status: %s).", len(endpoints), last_status)
            return {
                "ok": False,
                "status": "unavailable",
                "can_retry": True,
                "error": (
                    f"All {len(endpoints)} OpenStreetMap Overpass servers are temporarily busy or unreachable right now. "
                    "Please click Retry in a moment."
                ),
                "stores": [],
                "cached": False,
            }

        parsed_stores = []
        seen = set()
        for elem in payload.get("elements", [])[:result_limit]:
            tags = elem.get("tags") or {}
            name = (tags.get("name") or "").strip()
            if not name:
                continue

            el_lat = elem.get("lat") if "lat" in elem else (elem.get("center") or {}).get("lat")
            el_lon = elem.get("lon") if "lon" in elem else (elem.get("center") or {}).get("lon")
            if el_lat is None or el_lon is None:
                continue

            dedup = (name.lower(), round(float(el_lat), 4), round(float(el_lon), 4))
            if dedup in seen:
                continue
            seen.add(dedup)

            dist_km = haversine_km(lat, lon, float(el_lat), float(el_lon))
            category_tag = tags.get("shop") or tags.get("amenity") or "store"
            directions_url = (
                f"https://www.openstreetmap.org/directions?engine=fossgis_osrm_car"
                f"&route={quote(f'{lat:.5f},{lon:.5f};{float(el_lat):.5f},{float(el_lon):.5f}')}"
            )

            parsed_stores.append(
                {
                    "name": name,
                    "category": category_tag.replace("_", " ").title(),
                    "address": _format_osm_address(tags),
                    "lat": float(el_lat),
                    "lon": float(el_lon),
                    "distance_km": dist_km,
                    "distance_label": _format_distance(dist_km),
                    "opening_hours": (tags.get("opening_hours") or "").strip() or "Hours unavailable",
                    "rating_label": "Rating unavailable",
                    "price_label": "Price unavailable",
                    "directions_url": directions_url,
                    "data_source": "OpenStreetMap (Overpass API)",
                }
            )

        nearby_cache.set(cache_key, {"stores": parsed_stores, "endpoint": used_endpoint}, cache_ttl)
        stores = list(parsed_stores)
    else:
        stores = list(cached_entry["stores"])
        used_endpoint = cached_entry["endpoint"]

    if sort_by == "name":
        stores.sort(key=lambda s: s["name"].lower())
    else:
        stores.sort(key=lambda s: s["distance_km"])

    google_maps_search_url = (
        f"https://www.google.com/maps/search/{quote(query.strip(), safe='')}/@{lat:.5f},{lon:.5f},15z"
    )

    return {
        "ok": True,
        "provider": "OpenStreetMap Overpass API",
        "mirror_host": urlparse(used_endpoint).netloc,
        "attribution": "© OpenStreetMap contributors (ODbL)",
        "cached": from_cache,
        "cache_ttl_minutes": max(1, cache_ttl // 60),
        "sort": "name" if sort_by == "name" else "nearest",
        "count": len(stores),
        "nearest_store": min(stores, key=lambda s: s["distance_km"]) if stores else None,
        "google_maps_search_url": google_maps_search_url,
        "stores": stores,
    }


def _parse_numeric_price(item: dict) -> float | None:
    raw = item.get("extracted_price")
    if isinstance(raw, (int, float)) and math.isfinite(raw) and raw > 0:
        return round(float(raw), 2)
    return None


def _parse_numeric_rating(item: dict) -> float | None:
    raw = item.get("rating")
    if isinstance(raw, (int, float)) and math.isfinite(raw) and 0 <= raw <= 5:
        return round(float(raw), 2)
    return None


def compute_online_recommendations(products: list[dict]) -> dict:
    """
    Compute transparent recommendations strictly from comparable listed online data.
    Best overall value uses normalized 60% price + 40% rating ONLY across products
    that have BOTH a listed numeric price and a numeric rating.
    """
    priced = [p for p in products if p["extracted_price"] is not None]
    rated = [p for p in products if p["rating"] is not None]
    both = [p for p in products if p["extracted_price"] is not None and p["rating"] is not None]

    cheapest = min(priced, key=lambda p: p["extracted_price"]) if priced else None
    highest_rated = max(rated, key=lambda p: (p["rating"], p["reviews"] or 0)) if rated else None

    best_value = None
    value_method = None
    if len(both) >= 2:
        min_p = min(p["extracted_price"] for p in both)
        max_p = max(p["extracted_price"] for p in both)
        price_span = max_p - min_p
        min_r = min(p["rating"] for p in both)
        max_r = max(p["rating"] for p in both)
        rating_span = max_r - min_r

        def _score(p: dict) -> float:
            norm_price = 1.0 if price_span == 0 else (max_p - p["extracted_price"]) / price_span
            norm_rating = 1.0 if rating_span == 0 else (p["rating"] - min_r) / rating_span
            return round((0.6 * norm_price + 0.4 * norm_rating) * 100, 1)

        best = max(both, key=_score)
        best_value = {**best, "value_score": _score(best)}
        value_method = (
            "Normalized score (60% lower price + 40% higher rating) across "
            f"{len(both)} online listings with both listed price and rating."
        )
    elif len(both) == 1:
        best_value = {**both[0], "value_score": None}
        value_method = "Only 1 online listing had both a listed price and rating."

    return {
        "cheapest": cheapest,
        "highest_rated": highest_rated,
        "best_value": best_value,
        "value_method": value_method,
    }


def search_online_products(
    query: str,
    api_key: str,
    sort_by: str = "price_asc",
    cache_ttl: int = 1800,
) -> dict:
    """
    Search online products via SerpApi Google Shopping (India: gl=in, hl=en).
    Never invents prices or ratings; caches results to protect the 250/month free quota.
    """
    clean_key = (api_key or "").strip()
    if not clean_key:
        return {
            "ok": False,
            "connected": False,
            "status": "not_connected",
            "provider": "SerpApi (Google Shopping India)",
            "error": "Not connected. Add SERPAPI_API_KEY to your .env file to enable live online product comparison.",
            "products": [],
            "cached": False,
            "recommendations": {},
        }

    norm_q = query.strip().lower()
    cache_key = f"serpapi:in:{norm_q}"
    cached_items = online_cache.get(cache_key)
    from_cache = cached_items is not None

    if not from_cache:
        try:
            resp = requests.get(
                SERPAPI_ENDPOINT,
                params={
                    "engine": "google_shopping",
                    "q": query.strip(),
                    "gl": "in",
                    "hl": "en",
                    "api_key": clean_key,
                },
                timeout=12,
            )
            if resp.status_code == 429:
                return {
                    "ok": False,
                    "connected": True,
                    "status": "rate_limited",
                    "provider": "SerpApi (Google Shopping India)",
                    "error": "SerpApi quota or rate limit reached. Please try again later.",
                    "products": [],
                    "cached": False,
                    "recommendations": {},
                }
            if resp.status_code != 200:
                return {
                    "ok": False,
                    "connected": True,
                    "status": "error",
                    "provider": "SerpApi (Google Shopping India)",
                    "error": "Online product search service returned an error. Please check your configuration and try again.",
                    "products": [],
                    "cached": False,
                    "recommendations": {},
                }
            payload = resp.json()
            if payload.get("error"):
                # Never echo raw upstream messages that might reference keys
                return {
                    "ok": False,
                    "connected": True,
                    "status": "error",
                    "provider": "SerpApi (Google Shopping India)",
                    "error": "Online product search could not be completed by SerpApi.",
                    "products": [],
                    "cached": False,
                    "recommendations": {},
                }
        except Exception as exc:
            logger.warning("SerpApi request failed: %s", type(exc).__name__)
            return {
                "ok": False,
                "connected": True,
                "status": "error",
                "provider": "SerpApi (Google Shopping India)",
                "error": "Could not reach SerpApi right now. Please try again later.",
                "products": [],
                "cached": False,
                "recommendations": {},
            }

        parsed = []
        for item in payload.get("shopping_results", [])[:24]:
            title = (item.get("title") or "").strip()
            if not title:
                continue

            ext_price = _parse_numeric_price(item)
            raw_price_text = (item.get("price") or "").strip()
            if ext_price is not None:
                price_display = raw_price_text or f"₹{ext_price:,.2f}"
                price_verified = True
            else:
                price_display = "Price unavailable"
                price_verified = False

            rating = _parse_numeric_rating(item)
            reviews_raw = item.get("reviews")
            reviews = int(reviews_raw) if isinstance(reviews_raw, (int, float)) else None
            seller = (item.get("source") or "").strip() or "Unknown seller"

            product_url = is_safe_http_url(item.get("link")) or is_safe_http_url(item.get("product_link"))
            image_url = is_safe_http_url(item.get("thumbnail"))

            parsed.append(
                {
                    "title": title,
                    "price_display": price_display,
                    "extracted_price": ext_price,
                    "price_verified": price_verified,
                    "seller": seller,
                    "rating": rating,
                    "rating_display": f"{rating:.1f} / 5" if rating is not None else "Rating unavailable",
                    "reviews": reviews,
                    "link": product_url,
                    "image": image_url,
                    "delivery": (item.get("delivery") or "").strip(),
                    "data_source": "SerpApi (Google Shopping India)",
                }
            )

        online_cache.set(cache_key, parsed, cache_ttl)
        products = list(parsed)
    else:
        products = list(cached_items)

    # Sort while always keeping unavailable prices / ratings at the bottom
    if sort_by == "rating_desc":
        products.sort(key=lambda p: (p["rating"] is None, -(p["rating"] or 0), p["extracted_price"] or float("inf")))
    elif sort_by == "source_asc":
        products.sort(key=lambda p: (p["seller"].lower(), p["extracted_price"] is None, p["extracted_price"] or float("inf")))
    else:
        sort_by = "price_asc"
        products.sort(key=lambda p: (p["extracted_price"] is None, p["extracted_price"] or float("inf")))

    recommendations = compute_online_recommendations(products)

    return {
        "ok": True,
        "connected": True,
        "status": "ok",
        "provider": "SerpApi (Google Shopping India)",
        "cached": from_cache,
        "cache_ttl_minutes": max(1, cache_ttl // 60),
        "sort": sort_by,
        "count": len(products),
        "products": products,
        "recommendations": recommendations,
    }
