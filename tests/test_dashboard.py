"""Tests for dashboard calculations, empty states, charts API, and filtering."""

from datetime import date


def test_dashboard_empty_state_for_new_user(client, auth_helpers):
    auth_helpers["register"]()
    res = client.get("/")
    assert res.status_code == 200
    assert b"No transactions recorded yet" in res.data
    assert b"No insights yet" in res.data

    charts = client.get("/api/dashboard/charts").get_json()
    assert charts["monthly"]["has_data"] is False
    assert charts["categories"] == []


def test_dashboard_calculations_and_chart_api(client, auth_helpers):
    auth_helpers["register"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    travel_id = auth_helpers["get_category_id"]("Travel", "expense")
    token = auth_helpers["get_csrf"]()
    today = date.today().isoformat()

    # Add 10,000 income
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "income",
            "title": "Freelance Site",
            "amount": "10000",
            "category_id": salary_id,
            "tx_date": today,
            "payment_method": "Bank Transfer",
        },
    )
    # Add 2,500 food expense & 500 travel expense -> total expenses 3,000, savings 7,000 (70.0%)
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Groceries",
            "amount": "2500",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "UPI",
        },
    )
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Metro Pass",
            "amount": "500",
            "category_id": travel_id,
            "tx_date": today,
            "payment_method": "Debit Card",
        },
    )

    dash = client.get("/")
    assert dash.status_code == 200
    assert b"7,000.00" in dash.data
    assert b"10,000.00" in dash.data
    assert b"3,000.00" in dash.data
    assert b"70.0%" in dash.data
    assert b"Calculated Fact" in dash.data
    assert b"Food is your highest expense category" in dash.data

    charts = client.get("/api/dashboard/charts?scope=month").get_json()
    assert charts["monthly"]["has_data"] is True
    assert charts["monthly"]["income"][-1] == 10000.0
    assert charts["monthly"]["expenses"][-1] == 3000.0
    assert charts["monthly"]["savings"][-1] == 7000.0

    cats = charts["categories"]
    assert len(cats) == 2
    assert cats[0]["name"] == "Food"
    assert cats[0]["total"] == 2500.0
    assert cats[1]["name"] == "Travel"
    assert cats[1]["total"] == 500.0


def test_transaction_search_filter_and_sort(client, auth_helpers):
    auth_helpers["register"]()
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    edu_id = auth_helpers["get_category_id"]("Education", "expense")
    token = auth_helpers["get_csrf"]()

    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Coffee Shop",
            "amount": "150",
            "category_id": food_id,
            "tx_date": "2026-12-01",
            "payment_method": "UPI",
        },
        follow_redirects=True,
    )
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "expense",
            "title": "Python Textbook",
            "amount": "850",
            "category_id": edu_id,
            "tx_date": "2026-12-10",
            "payment_method": "Credit Card",
        },
        follow_redirects=True,
    )

    search_res = client.get("/expenses?q=Coffee")
    assert b"Coffee Shop" in search_res.data
    assert b"Python Textbook" not in search_res.data

    method_res = client.get("/expenses?payment_method=Credit+Card")
    assert b"Python Textbook" in method_res.data
    assert b"Coffee Shop" not in method_res.data

    sort_res = client.get("/expenses?sort=amount_desc")
    assert sort_res.data.index(b"Python Textbook") < sort_res.data.index(b"Coffee Shop")
