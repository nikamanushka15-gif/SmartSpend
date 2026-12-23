"""Authentication, password hashing, CSRF, and route protection tests."""

from app.db import get_db


def test_unauthenticated_redirects_to_login(client):
    # "/" now serves the public landing page; protected pages still redirect to /login
    landing = client.get("/")
    assert landing.status_code == 200
    assert b"Get Started" in landing.data

    res = client.get("/transactions")
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]

    api_res = client.get("/api/dashboard/charts")
    assert api_res.status_code == 401


def test_registration_hashes_password_and_creates_settings(client, app, auth_helpers):
    res = auth_helpers["register"](full_name="Asha Verma", email="Asha@Example.com", password="Password123")
    assert res.status_code == 200
    assert b"Welcome to SmartSpend, Asha Verma!" in res.data

    with app.app_context():
        db = get_db()
        user = db.execute("SELECT id, email, password_hash FROM users WHERE email = ?", ("asha@example.com",)).fetchone()
        assert user is not None
        assert user["password_hash"] != "Password123"
        assert user["password_hash"].startswith(("scrypt:", "pbkdf2:"))

        settings = db.execute("SELECT currency FROM user_settings WHERE user_id = ?", (user["id"],)).fetchone()
        assert settings is not None
        assert settings["currency"] == "INR"


def test_registration_validation_errors(auth_helpers):
    bad_pw = auth_helpers["register"](email="u1@example.com", password="short")
    assert b"at least 8 characters" in bad_pw.data

    no_digit = auth_helpers["register"](email="u2@example.com", password="OnlyLettersHere")
    assert b"at least one letter and one number" in no_digit.data

    mismatch = auth_helpers["register"](email="u3@example.com", password="Password1", confirm="Password2")
    assert b"Passwords do not match" in mismatch.data

    bad_email = auth_helpers["register"](email="not-an-email", password="Password1")
    assert b"valid email" in bad_email.data

    auth_helpers["register"](email="dup@example.com", password="Password1")
    auth_helpers["logout"]()
    dup = auth_helpers["register"](email="DUP@example.com", password="Password1")
    assert b"already exists" in dup.data


def test_login_and_logout_flow(auth_helpers):
    auth_helpers["register"](email="user@example.com", password="Password1")
    auth_helpers["logout"]()

    bad = auth_helpers["login"](email="user@example.com", password="WrongPassword9")
    assert b"Invalid email or password" in bad.data

    ok = auth_helpers["login"](email="user@example.com", password="Password1")
    assert b"Welcome back" in ok.data
    assert b"Total Balance" in ok.data


def test_csrf_protection_blocks_missing_token(client):
    res = client.post("/login", data={"email": "a@b.com", "password": "Password1"})
    assert res.status_code == 403


def test_forgot_password_is_honest_about_smtp(client, auth_helpers):
    token = auth_helpers["get_csrf"]("/forgot-password")
    res = client.post("/forgot-password", data={"csrf_token": token, "email": "user@example.com"}, follow_redirects=True)
    assert res.status_code == 200
    assert b"not configured" in res.data


def test_all_sidebar_routes_return_200_when_authenticated(client, auth_helpers):
    auth_helpers["register"]()
    routes = [
        "/",
        "/transactions",
        "/income",
        "/expenses",
        "/budgets",
        "/analytics",
        "/savings",
        "/recurring",
        "/splits",
        "/calendar",
        "/shopping",
        "/assistant",
        "/reports",
        "/notifications",
        "/settings",
    ]
    for path in routes:
        res = client.get(path)
        assert res.status_code == 200, f"Route {path} returned {res.status_code}"


def test_sidebar_toggle_markup_and_assets(client, auth_helpers):
    auth_helpers["register"]()
    html = client.get("/").data.decode("utf-8")
    assert 'id="appShell"' in html
    assert 'id="sidebar"' in html
    assert 'id="sidebarCloseBtn"' in html
    assert 'id="mobileMenuBtn"' in html
    assert 'aria-controls="sidebar"' in html

    css = client.get("/static/css/style.css").data.decode("utf-8")
    assert ".app-shell.sidebar-collapsed .sidebar" in css
    assert ".app-shell.sidebar-collapsed .main-area" in css
    assert ".app-shell.sidebar-collapsed .mobile-menu-btn" in css

    js = client.get("/static/js/app.js").data.decode("utf-8")
    assert "sidebar-collapsed" in js
    assert "matchMedia" in js

