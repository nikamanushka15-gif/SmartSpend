"""Tests for income CRUD, expense CRUD, custom categories, filtering, and user isolation."""

from datetime import date
from app.db import get_db


def test_income_and_expense_crud(client, app, auth_helpers):
    auth_helpers["register"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    token = auth_helpers["get_csrf"]()
    today = date.today().isoformat()

    # Add income
    res = client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "income",
            "title": "Internship Stipend",
            "amount": "15000.50",
            "category_id": salary_id,
            "tx_date": today,
            "payment_method": "Bank Transfer",
            "notes": "Monthly stipend",
            "next": "/income",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Internship Stipend" in res.data

    # Add expense
    res = client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Lunch Thali",
            "amount": "180.00",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "UPI",
            "notes": "Canteen",
            "next": "/expenses",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Lunch Thali" in res.data

    # Lookup expense ID
    with app.app_context():
        exp_row = get_db().execute("SELECT id FROM transactions WHERE title = 'Lunch Thali'").fetchone()
        exp_id = exp_row["id"]

    # Edit expense
    res = client.post(
        f"/transactions/{exp_id}/edit",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Dinner Combo",
            "amount": "250.25",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "Cash",
            "notes": "Updated",
            "next": "/expenses",
        },
        follow_redirects=True,
    )
    assert b"Dinner Combo" in res.data
    assert b"250.25" in res.data

    # API GET returns updated record
    api_get = client.get(f"/api/transactions/{exp_id}")
    assert api_get.status_code == 200
    assert api_get.get_json()["title"] == "Dinner Combo"

    # Delete expense
    del_res = client.post(
        f"/transactions/{exp_id}/delete",
        data={"csrf_token": token, "next": "/expenses"},
        follow_redirects=True,
    )
    assert b"Transaction deleted" in del_res.data
    assert client.get(f"/api/transactions/{exp_id}").status_code == 404


def test_custom_category_create_duplicate_and_delete_preserves_history(client, app, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/expenses")
    today = date.today().isoformat()

    # Create custom category
    res = client.post(
        "/categories/add",
        data={"csrf_token": token, "name": "Hostel Mess", "kind": "expense", "color": "#2dd4bf", "next": "/expenses"},
        follow_redirects=True,
    )
    assert b"Hostel Mess" in res.data

    # Duplicate blocked (case-insensitive)
    dup = client.post(
        "/categories/add",
        data={"csrf_token": token, "name": "hostel mess", "kind": "expense", "color": "#38bdf8", "next": "/expenses"},
        follow_redirects=True,
    )
    assert b"already exists" in dup.data

    with app.app_context():
        cat_id = get_db().execute("SELECT id FROM categories WHERE name = 'Hostel Mess'").fetchone()["id"]

    # Create expense under custom category
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Mess Fee",
            "amount": "3200",
            "category_id": cat_id,
            "tx_date": today,
            "payment_method": "UPI",
            "next": "/expenses",
        },
    )

    # Delete custom category — transaction should still keep its snapshot name "Hostel Mess"
    client.post(f"/categories/{cat_id}/delete", data={"csrf_token": token, "next": "/expenses"})
    with app.app_context():
        tx = get_db().execute("SELECT category_id, category_name FROM transactions WHERE title = 'Mess Fee'").fetchone()
        assert tx["category_id"] is None
        assert tx["category_name"] == "Hostel Mess"


def test_validation_rejects_bad_transaction_inputs(client, auth_helpers):
    auth_helpers["register"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    token = auth_helpers["get_csrf"]()

    # Negative amount
    r1 = client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Bad",
            "amount": "-50",
            "category_id": food_id,
            "tx_date": date.today().isoformat(),
            "payment_method": "Cash",
        },
        follow_redirects=True,
    )
    assert b"positive number" in r1.data

    # Income source used with expense type must be rejected
    r2 = client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Mismatched",
            "amount": "100",
            "category_id": salary_id,
            "tx_date": date.today().isoformat(),
            "payment_method": "UPI",
        },
        follow_redirects=True,
    )
    assert b"not found or is not accessible" in r2.data


def test_strict_user_data_isolation(client, app, auth_helpers):
    # User A registers and adds a private expense + custom category
    auth_helpers["register"](full_name="Alice", email="alice@example.com", password="Password1")
    token_a = auth_helpers["get_csrf"]()
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    today = date.today().isoformat()

    client.post(
        "/categories/add",
        data={"csrf_token": token_a, "name": "AliceSecretCat", "kind": "expense", "color": "#818cf8"},
    )
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token_a,
            "type": "expense",
            "title": "Alice Private Purchase",
            "amount": "999.00",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "Debit Card",
        },
    )

    with app.app_context():
        db = get_db()
        alice_tx_id = db.execute("SELECT id FROM transactions WHERE title = 'Alice Private Purchase'").fetchone()["id"]
        alice_cat_id = db.execute("SELECT id FROM categories WHERE name = 'AliceSecretCat'").fetchone()["id"]

    auth_helpers["logout"]()

    # User B registers
    auth_helpers["register"](full_name="Bob", email="bob@example.com", password="Password1")
    token_b = auth_helpers["get_csrf"]()

    # Bob cannot see Alice's data on dashboard or transactions
    assert b"Alice Private Purchase" not in client.get("/transactions").data
    assert b"Alice Private Purchase" not in client.get("/").data

    # Bob cannot read, edit, or delete Alice's transaction
    assert client.get(f"/api/transactions/{alice_tx_id}").status_code == 404
    edit_res = client.post(
        f"/transactions/{alice_tx_id}/edit",
        data={
            "csrf_token": token_b,
            "type": "expense",
            "title": "Hacked",
            "amount": "1",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "Cash",
        },
        follow_redirects=True,
    )
    assert b"Transaction not found" in edit_res.data

    del_res = client.post(
        f"/transactions/{alice_tx_id}/delete",
        data={"csrf_token": token_b},
        follow_redirects=True,
    )
    assert b"Transaction not found" in del_res.data

    # Bob cannot assign Alice's private custom category
    cat_use = client.post(
        "/transactions/add",
        data={
            "csrf_token": token_b,
            "type": "expense",
            "title": "Sneaky",
            "amount": "50",
            "category_id": alice_cat_id,
            "tx_date": today,
            "payment_method": "UPI",
        },
        follow_redirects=True,
    )
    assert b"not found or is not accessible" in cat_use.data

    # Confirm Alice's transaction is completely intact
    with app.app_context():
        still_there = get_db().execute("SELECT title FROM transactions WHERE id = ?", (alice_tx_id,)).fetchone()
        assert still_there is not None
        assert still_there["title"] == "Alice Private Purchase"


def test_expenses_page_renders_search_filter_sort_form(client, auth_helpers):
    """Explicitly verify /expenses renders the full inline GET filter form connected to transactions.expenses."""
    auth_helpers["register"]()
    res = client.get("/expenses")
    assert res.status_code == 200
    html = res.data.decode("utf-8")

    # Form element points to /expenses with method GET
    assert 'method="GET" action="/expenses"' in html
    assert 'class="filter-bar"' in html
    assert 'role="search"' in html

    # All required controls are present in the rendered form
    for fragment in (
        'id="expQ" name="q"',
        'id="expCat" name="category_id"',
        'id="expPay" name="payment_method"',
        'id="expFrom" name="date_from"',
        'id="expTo" name="date_to"',
        'id="expSort" name="sort"',
        "Newest first",
        "Oldest first",
        "Highest amount",
        "Lowest amount",
        "Title (A–Z)",
        "Apply Filters",
        'href="/expenses"',
        "Reset",
    ):
        assert fragment in html, f"Expected {fragment!r} on /expenses"

