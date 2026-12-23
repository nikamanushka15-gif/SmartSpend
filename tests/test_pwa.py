"""Tests for PWA manifest, icons, offline fallback, and safe service worker."""

import json


def test_pwa_manifest_and_png_icons(client):
    resp = client.get("/static/manifest.json")
    assert resp.status_code == 200
    manifest = json.loads(resp.get_data(as_text=True))

    assert manifest["name"].startswith("SmartSpend")
    assert manifest["short_name"] == "SmartSpend"
    assert manifest["start_url"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] == "#2563eb"
    assert manifest["background_color"] == "#070d19"

    icons = manifest["icons"]
    sizes = {icon["sizes"] for icon in icons}
    purposes = {icon.get("purpose", "any") for icon in icons}
    assert "192x192" in sizes
    assert "512x512" in sizes
    assert "maskable" in purposes

    for icon in icons:
        icon_resp = client.get(icon["src"])
        assert icon_resp.status_code == 200
        assert icon_resp.content_type == "image/png"
        assert icon_resp.data.startswith(b"\x89PNG\r\n\x1a\n")

    apple_resp = client.get("/static/icons/apple-touch-icon.png")
    assert apple_resp.status_code == 200
    assert apple_resp.data.startswith(b"\x89PNG\r\n\x1a\n")


def test_service_worker_root_scope_headers_and_privacy_rules(client):
    resp = client.get("/sw.js")
    assert resp.status_code == 200
    assert resp.headers.get("Service-Worker-Allowed") == "/"
    assert "no-cache" in (resp.headers.get("Cache-Control") or "")
    assert "javascript" in (resp.content_type or "")

    js = resp.get_data(as_text=True)
    # Must explicitly allowlist only /static/ assets
    assert "STATIC_ALLOWLIST" in js
    assert 'url.pathname.startsWith("/static/")' in js
    # Must NOT cache private routes, API responses, or navigation HTML
    assert 'request.mode === "navigate"' in js
    assert "fetch(request).catch(() => caches.match(OFFLINE_URL))" in js
    assert "/api/" not in js.split("STATIC_ALLOWLIST = new Set([")[1].split("]);")[0]
    assert "/transactions" not in js
    assert "/budgets" not in js
    assert "/dashboard" not in js
    # Only a single cache.put call guarded by isCacheableStaticRequest
    assert js.count("cache.put(") == 1
    assert "if (isCacheableStaticRequest(request))" in js


def test_offline_page_and_template_pwa_links(client, auth_helpers):
    offline = client.get("/static/offline.html")
    assert offline.status_code == 200
    offline_html = offline.get_data(as_text=True)
    assert "You are offline" in offline_html
    assert "does not cache your private financial data" in offline_html

    # Landing page (logged out)
    landing_html = client.get("/").get_data(as_text=True)
    assert 'rel="manifest"' in landing_html
    assert "manifest.json" in landing_html
    assert "apple-touch-icon.png" in landing_html
    assert 'navigator.serviceWorker.register("/sw.js"' in landing_html

    # Auth page
    login_html = client.get("/login").get_data(as_text=True)
    assert "manifest.json" in login_html
    assert "apple-touch-icon.png" in login_html

    # Logged-in dashboard
    auth_helpers["register"](full_name="PWA User", email="pwa@example.com")
    dash_html = client.get("/").get_data(as_text=True)
    assert "manifest.json" in dash_html
    assert "apple-touch-icon.png" in dash_html
    assert 'id="pwaInstallBtn"' in dash_html
    app_js = client.get("/static/js/app.js").get_data(as_text=True)
    assert 'navigator.serviceWorker.register("/sw.js"' in app_js
