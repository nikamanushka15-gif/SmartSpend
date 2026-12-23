"""Tests for the public landing page served on '/' to logged-out visitors."""


def test_logged_out_root_serves_distinct_public_landing_page(client):
    res = client.get("/")
    assert res.status_code == 200
    html = res.data.decode("utf-8")

    # Visually distinct marketing shell (no dashboard sidebar/topbar)
    assert "landing.css" in html
    assert "lp-hero" in html
    assert 'id="sidebar"' not in html
    assert "Total Balance" not in html

    # Real hero, CTAs, and feature cards only
    assert "Spend smart." in html
    assert 'href="/login"' in html
    assert 'href="/register"' in html
    assert "Log in" in html
    assert "Get Started" in html
    for feature in (
        "Income &amp; Expenses",
        "Budgets &amp; IST Alerts",
        "Analytics &amp; Charts",
        "Savings Goals",
        "Recurring Expenses",
        "Split Expenses",
        "Calendar &amp; Reports",
        "Smart Shopping &amp; AI",
    ):
        assert feature in html

    # Illustrative card must be clearly marked as a preview (never fake user balance)
    assert "Layout Preview" in html
    assert 'name="viewport"' in html
    assert "viewport-fit=cover" in html

    # Mobile header menu structure & honest WhatsApp copy
    assert 'id="lpNavMenu"' in html
    assert 'aria-controls="lpNavMenu"' in html
    assert "WhatsApp alerts" in html
    assert "pending Meta approval" in html
    assert "WhatsApp alerts built in" not in html
    assert "WhatsApp alerts (coming soon)" not in html

    # Dedicated stylesheet is served cleanly with mobile overlay menu + safe-area inset
    css_res = client.get("/static/css/landing.css")
    assert css_res.status_code == 200
    css_text = css_res.data.decode("utf-8")
    assert "--lp-bg" in css_text
    assert "env(safe-area-inset-top" in css_text
    assert ".lp-nav.open .lp-nav-menu" in css_text
    assert "position: absolute;" in css_text
    assert ".lp-nav.open .lp-nav-inner" not in css_text


def test_logged_in_root_serves_dashboard(client, auth_helpers):
    auth_helpers["register"](email="dashview@example.com")
    res = client.get("/")
    assert res.status_code == 200
    html = res.data.decode("utf-8")

    assert "Total Balance" in html
    assert 'id="sidebar"' in html
    assert "lp-hero" not in html
