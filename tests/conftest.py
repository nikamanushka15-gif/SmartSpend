"""Pytest fixtures for isolated SmartSpend testing."""

import re
import pytest

from app import create_app
from app.db import get_db


def extract_csrf(html_bytes: bytes) -> str:
    """Extract the CSRF token from a rendered HTML page's meta tag."""
    text = html_bytes.decode("utf-8", errors="ignore")
    match = re.search(r'<meta name="csrf-token" content="([^"]+)"', text)
    assert match, "CSRF meta tag not found in HTML response"
    return match.group(1)


@pytest.fixture
def app(tmp_path):
    """Create a fresh Flask app backed by a temporary SQLite database."""
    db_file = tmp_path / "test_smartspend.db"
    application = create_app(
        config_name="testing",
        config_overrides={"DATABASE_PATH": str(db_file), "DATABASE_URL": ""},
    )
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_helpers(client, app):
    """Helper methods for registering, logging in, and querying category IDs."""

    def register(full_name="Test User", email="test@example.com", password="Password1", confirm=None):
        page = client.get("/register")
        token = extract_csrf(page.data)
        return client.post(
            "/register",
            data={
                "csrf_token": token,
                "full_name": full_name,
                "email": email,
                "password": password,
                "confirm_password": password if confirm is None else confirm,
            },
            follow_redirects=True,
        )

    def login(email="test@example.com", password="Password1"):
        page = client.get("/login")
        token = extract_csrf(page.data)
        return client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": email,
                "password": password,
            },
            follow_redirects=True,
        )

    def logout():
        page = client.get("/")
        token = extract_csrf(page.data)
        return client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

    def get_category_id(name: str, kind: str = "expense") -> int:
        with app.app_context():
            row = get_db().execute(
                "SELECT id FROM categories WHERE name = ? AND kind = ? AND user_id IS NULL",
                (name, kind),
            ).fetchone()
            assert row is not None, f"Category {name} ({kind}) not seeded"
            return int(row["id"])

    def get_csrf(url="/") -> str:
        res = client.get(url)
        assert res.status_code == 200
        return extract_csrf(res.data)

    return {
        "register": register,
        "login": login,
        "logout": logout,
        "get_category_id": get_category_id,
        "get_csrf": get_csrf,
    }
