"""Tests for Phase 4B: Smart Shopping (mocked Overpass & SerpApi, caching, rate limits, URL safety)."""

import logging
from unittest.mock import MagicMock, patch

import requests

from app.services.shopping import (
    _build_overpass_query,
    is_safe_http_url,
    nearby_cache,
    nearby_rate_limiter,
    online_cache,
    online_rate_limiter,
    parse_overpass_urls,
)


def _reset_state():
    nearby_cache.clear()
    online_cache.clear()
    nearby_rate_limiter.reset()
    online_rate_limiter.reset()


def test_url_safety_and_overpass_query_sanitization():
    assert is_safe_http_url("https://example.com/product") == "https://example.com/product"
    assert is_safe_http_url("javascript:alert(1)") == ""
    assert is_safe_http_url("data:text/html,<script>alert(1)</script>") == ""
    assert is_safe_http_url("") == ""

    ql = _build_overpass_query('coffee"]["amenity"="bank', 19.076, 72.877, 3000)
    assert '"]["' not in ql.replace('["shop"]["name"', '').replace('["amenity"="cafe"]["name"', '')


def test_shopping_page_auth_csrf_and_no_key_exposure(client, app, auth_helpers):
    _reset_state()
    assert client.get("/shopping").status_code == 302
    assert client.post("/api/shopping/online", json={"query": "coffee"}).status_code == 403
    assert client.post("/api/shopping/nearby", json={"query": "coffee", "lat": 19, "lon": 72}).status_code == 403

    app.config["SERPAPI_API_KEY"] = "secret-serpapi-key-never-leak"
    auth_helpers["register"]()
    html = client.get("/shopping").data.decode("utf-8")
    js = client.get("/static/js/shopping.js").data.decode("utf-8")

    assert "secret-serpapi-key-never-leak" not in html
    assert "secret-serpapi-key-never-leak" not in js
    assert "OpenStreetMap contributors" in html
    assert "ODbL" in html
    assert "leaflet" in html.lower()


def test_nearby_overpass_mocked_labels_caching_and_errors(client, app, auth_helpers):
    _reset_state()
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")

    # Invalid coordinates rejected
    bad = client.post(
        "/api/shopping/nearby",
        json={"query": "coffee", "lat": 999, "lon": 72.87},
        headers={"X-CSRF-Token": token},
    )
    assert bad.status_code == 400

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "elements": [
            {
                "type": "node",
                "lat": 19.0800,
                "lon": 72.8800,
                "tags": {
                    "name": "Far Cafe",
                    "amenity": "cafe",
                    "addr:street": "MG Road",
                    "addr:city": "Mumbai",
                    "opening_hours": "Mo-Su 08:00-22:00",
                },
            },
            {
                "type": "way",
                "center": {"lat": 19.0762, "lon": 72.8778},
                "tags": {"name": "Near Brew", "amenity": "cafe"},
            },
        ]
    }

    with patch("app.services.shopping.requests.post", return_value=fake_resp) as mock_post:
        r1 = client.post(
            "/api/shopping/nearby",
            json={"query": "coffee", "lat": 19.0760, "lon": 72.8777, "radius_m": 3000, "sort": "nearest"},
            headers={"X-CSRF-Token": token},
        )
        assert r1.status_code == 200
        d1 = r1.get_json()
        assert d1["ok"] is True
        assert d1["cached"] is False
        assert d1["count"] == 2
        assert d1["stores"][0]["name"] == "Near Brew"
        assert d1["stores"][0]["rating_label"] == "Rating unavailable"
        assert d1["stores"][0]["price_label"] == "Price unavailable"
        assert d1["stores"][0]["opening_hours"] == "Hours unavailable"
        assert d1["stores"][1]["address"] == "MG Road, Mumbai"
        assert "openstreetmap.org/directions" in d1["stores"][0]["directions_url"]
        assert "SmartSpend" in mock_post.call_args.kwargs["headers"]["User-Agent"]

        # Second call hits cache (no second HTTP call to Overpass!)
        r2 = client.post(
            "/api/shopping/nearby",
            json={"query": "coffee", "lat": 19.0761, "lon": 72.8776, "radius_m": 3000, "sort": "name"},
            headers={"X-CSRF-Token": token},
        )
        d2 = r2.get_json()
        assert d2["cached"] is True
        assert d2["stores"][0]["name"] == "Far Cafe"
        assert mock_post.call_count == 1


def test_online_serpapi_not_connected_mocked_sorting_cache_and_rate_limit(client, app, auth_helpers):
    _reset_state()
    app.config["SERPAPI_API_KEY"] = ""
    app.config["SHOPPING_RATE_LIMIT_PER_MIN"] = 2

    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")

    # UI shows Not connected when key missing
    assert b"Not connected" in client.get("/shopping").data

    # API returns honest not_connected without calling SerpApi
    with patch("app.services.shopping.requests.get") as mock_get:
        r_nc = client.post(
            "/api/shopping/online",
            json={"query": "notebooks"},
            headers={"X-CSRF-Token": token},
        )
        assert r_nc.status_code == 200
        d_nc = r_nc.get_json()
        assert d_nc["connected"] is False
        assert d_nc["status"] == "not_connected"
        assert "Not connected" in d_nc["error"]
        mock_get.assert_not_called()

    # Now configure API key and mock SerpApi Google Shopping India response
    app.config["SERPAPI_API_KEY"] = "test-serpapi-key"
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "shopping_results": [
            {
                "title": "Premium Notebook Pack",
                "price": "₹499",
                "extracted_price": 499,
                "source": "Amazon India",
                "rating": 4.8,
                "reviews": 220,
                "link": "https://amazon.in/dp/demo1",
                "thumbnail": "https://images.example.com/nb1.jpg",
            },
            {
                "title": "Budget Notebook Set",
                "price": "₹199",
                "extracted_price": 199,
                "source": "Flipkart",
                "rating": 4.1,
                "reviews": 80,
                "link": "https://flipkart.com/demo2",
                "thumbnail": "javascript:alert(1)",
            },
            {
                "title": "Unpriced Notebook",
                "source": "Local Mart",
                "link": "javascript:evil()",
            },
        ]
    }

    with patch("app.services.shopping.requests.get", return_value=fake_resp) as mock_get:
        r1 = client.post(
            "/api/shopping/online",
            json={"query": "notebooks", "sort": "price_asc"},
            headers={"X-CSRF-Token": token},
        )
        assert r1.status_code == 200
        d1 = r1.get_json()
        assert d1["connected"] is True
        assert d1["cached"] is False
        assert d1["products"][0]["title"] == "Budget Notebook Set"
        assert d1["products"][0]["image"] == ""  # javascript: URL stripped!
        assert d1["products"][2]["title"] == "Unpriced Notebook"
        assert d1["products"][2]["price_display"] == "Price unavailable"
        assert d1["products"][2]["rating_display"] == "Rating unavailable"
        assert d1["products"][2]["link"] == ""  # javascript: URL stripped!
        assert d1["recommendations"]["cheapest"]["title"] == "Budget Notebook Set"
        assert d1["recommendations"]["highest_rated"]["title"] == "Premium Notebook Pack"
        assert d1["recommendations"]["best_value"] is not None

        # Verify India localization params sent
        sent_params = mock_get.call_args.kwargs["params"]
        assert sent_params["engine"] == "google_shopping"
        assert sent_params["gl"] == "in"
        assert sent_params["hl"] == "en"

        # Second call hits cache & sorts by rating_desc without calling SerpApi again
        r2 = client.post(
            "/api/shopping/online",
            json={"query": "notebooks", "sort": "rating_desc"},
            headers={"X-CSRF-Token": token},
        )
        d2 = r2.get_json()
        assert d2["cached"] is True
        assert d2["products"][0]["title"] == "Premium Notebook Pack"
        assert mock_get.call_count == 1

    # Third call within minute hits rate limit (HTTP 429)
    r3 = client.post(
        "/api/shopping/online",
        json={"query": "shoes"},
        headers={"X-CSRF-Token": token},
    )
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers


def test_online_serpapi_failure_never_leaks_key(client, app, auth_helpers):
    _reset_state()
    app.config["SERPAPI_API_KEY"] = "top-secret-serp-key"
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")

    with patch("app.services.shopping.requests.get", side_effect=RuntimeError("bad key top-secret-serp-key")):
        res = client.post(
            "/api/shopping/online",
            json={"query": "headphones"},
            headers={"X-CSRF-Token": token},
        )
        assert res.status_code == 502
        body = res.get_json()
        assert "top-secret-serp-key" not in str(body)
        assert "bad key" not in str(body)


def test_overpass_url_parsing_and_query_bounds():
    urls = parse_overpass_urls("https://m1.example/api, javascript:evil(), https://m2.example/api")
    assert urls == ["https://m1.example/api", "https://m2.example/api"]

    # Falls back to built-in mirrors when empty/invalid
    defaults = parse_overpass_urls("not-a-url")
    assert len(defaults) >= 2
    assert all(u.startswith("https://") for u in defaults)

    ql = _build_overpass_query("coffee", 19.076, 72.8777, 2000, timeout_s=8, limit=20)
    assert "[timeout:8]" in ql
    assert "out center 20;" in ql


def test_overpass_retry_once_on_primary_succeeds(client, app, auth_helpers):
    _reset_state()
    app.config["OVERPASS_API_URLS"] = "https://primary.example/api/interpreter,https://backup.example/api/interpreter"
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")

    good_resp = MagicMock()
    good_resp.status_code = 200
    good_resp.json.return_value = {
        "elements": [
            {
                "type": "node",
                "lat": 19.0765,
                "lon": 72.8780,
                "tags": {"name": "Retry Cafe", "amenity": "cafe"},
            }
        ]
    }

    with (
        patch("app.services.shopping.time.sleep") as mock_sleep,
        patch(
            "app.services.shopping.requests.post",
            side_effect=[requests.ReadTimeout("timed out"), good_resp],
        ) as mock_post,
    ):
        res = client.post(
            "/api/shopping/nearby",
            json={"query": "coffee", "lat": 19.076, "lon": 72.8777, "radius_m": 2000},
            headers={"X-CSRF-Token": token},
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data["ok"] is True
        assert data["mirror_host"] == "primary.example"
        assert data["stores"][0]["name"] == "Retry Cafe"
        assert mock_post.call_count == 2
        assert mock_sleep.call_count == 1
        assert "SmartSpend" in mock_post.call_args.kwargs["headers"]["User-Agent"]
        assert mock_post.call_args.kwargs["timeout"] == 8


def test_overpass_fallback_after_http_error_and_html_200(client, app, auth_helpers, caplog):
    _reset_state()
    app.config["OVERPASS_API_URLS"] = (
        "https://m1.example/api/interpreter,"
        "https://m2.example/api/interpreter,"
        "https://m3.example/api/interpreter"
    )
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")

    err_504 = MagicMock()
    err_504.status_code = 504

    html_200 = MagicMock()
    html_200.status_code = 200
    html_200.headers = {"Content-Type": "text/html; charset=utf-8"}
    html_200.json.side_effect = ValueError("Expecting value")

    good_resp = MagicMock()
    good_resp.status_code = 200
    good_resp.json.return_value = {
        "elements": [
            {
                "type": "node",
                "lat": 19.0768,
                "lon": 72.8781,
                "tags": {"name": "Mirror Cafe", "amenity": "cafe"},
            }
        ]
    }

    with (
        caplog.at_level(logging.WARNING, logger="app.services.shopping"),
        patch("app.services.shopping.time.sleep"),
        patch(
            "app.services.shopping.requests.post",
            side_effect=[err_504, err_504, html_200, html_200, good_resp],
        ) as mock_post,
    ):
        res = client.post(
            "/api/shopping/nearby",
            json={"query": "coffee", "lat": 19.07612, "lon": 72.87773, "radius_m": 2000},
            headers={"X-CSRF-Token": token},
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data["ok"] is True
        assert data["mirror_host"] == "m3.example"
        assert data["stores"][0]["name"] == "Mirror Cafe"
        assert mock_post.call_count == 5

    # Verify HTTP status and non-JSON warning logged WITHOUT user coordinates
    logs = caplog.text
    assert "HTTP 504" in logs
    assert "non-JSON" in logs
    assert "19.076" not in logs
    assert "72.877" not in logs


def test_overpass_all_mirrors_fail_logs_without_coords_and_allows_retry(client, app, auth_helpers, caplog):
    _reset_state()
    app.config["OVERPASS_API_URLS"] = "https://m1.example/api/interpreter,https://m2.example/api/interpreter"
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")

    err_504 = MagicMock()
    err_504.status_code = 504

    with (
        caplog.at_level(logging.WARNING, logger="app.services.shopping"),
        patch("app.services.shopping.time.sleep"),
        patch(
            "app.services.shopping.requests.post",
            side_effect=[
                requests.ReadTimeout("timeout near 19.07612,72.87773"),
                requests.ReadTimeout("timeout near 19.07612,72.87773"),
                err_504,
                err_504,
            ],
        ) as mock_post,
    ):
        res = client.post(
            "/api/shopping/nearby",
            json={"query": "coffee", "lat": 19.07612, "lon": 72.87773, "radius_m": 2000},
            headers={"X-CSRF-Token": token},
        )
        assert res.status_code == 502
        data = res.get_json()
        assert data["ok"] is False
        assert data["can_retry"] is True
        assert "Retry" in data["error"]
        assert mock_post.call_count == 4

    logs = caplog.text
    assert "ReadTimeout" in logs
    assert "HTTP 504" in logs
    assert "19.076" not in logs
    assert "72.877" not in logs

    # Verify UI JS renders a Retry button
    js = client.get("/static/js/shopping.js").data.decode("utf-8")
    assert '"Retry"' in js


def test_grocery_and_vegetable_overpass_tags_and_empty_google_maps_link(client, app, auth_helpers):
    _reset_state()
    for term in ("grocery", "groceries", "vegetables", "vegetable"):
        ql = _build_overpass_query(term, 19.0760, 72.8777, 2000, timeout_s=8, limit=20)
        for tag in (
            '["shop"="greengrocer"]',
            '["shop"="supermarket"]',
            '["shop"="convenience"]',
            '["shop"="general"]',
            '["amenity"="marketplace"]',
        ):
            assert f"node(around:2000,19.07600,72.87770){tag};" in ql
            assert f"way(around:2000,19.07600,72.87770){tag};" in ql

    # Empty result returns a Google Maps fallback URL for same keyword + location (zero invented shops)
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/shopping")
    empty_resp = MagicMock()
    empty_resp.status_code = 200
    empty_resp.json.return_value = {"elements": []}

    with patch("app.services.shopping.requests.post", return_value=empty_resp):
        res = client.post(
            "/api/shopping/nearby",
            json={"query": "fresh vegetables", "lat": 19.0760, "lon": 72.8777, "radius_m": 2000},
            headers={"X-CSRF-Token": token},
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data["count"] == 0
        assert data["stores"] == []
        assert data["google_maps_search_url"] == (
            "https://www.google.com/maps/search/fresh%20vegetables/@19.07600,72.87770,15z"
        )

    # Confirm misleading "Verified" badge was removed from shopping.js
    js = client.get("/static/js/shopping.js").data.decode("utf-8")
    assert '"Search on Google Maps"' in js
    assert '"Verified"' not in js
    assert '"SerpApi Verified"' not in js


def test_shopping_voice_search_ui_languages_and_handlers(client, auth_helpers):
    auth_helpers["register"](email="voice@example.com")
    html = client.get("/shopping").data.decode("utf-8")
    assert 'id="voiceSearchBtn"' in html
    assert 'id="voiceLang"' in html
    assert 'id="voiceStatus"' in html
    for code in ("en-IN", "mr-IN", "hi-IN"):
        assert f'value="{code}"' in html

    js = client.get("/static/js/shopping.js").data.decode("utf-8")
    assert "webkitSpeechRecognition" in js
    assert "not-allowed" in js
    assert "no-speech" in js
    assert "Recognised" in js
    assert "not supported in this browser" in js
    assert "7000" in js  # silence timeout safety net
