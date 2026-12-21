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

    # Date range filter
    date_res = client.get("/expenses?date_from=2026-12-05&date_to=2026-12-15")
    assert b"Python Textbook" in date_res.data
    assert b"Coffee Shop" not in date_res.data

    # Empty filter result shows clear-filters state
    empty_res = client.get("/expenses?q=NonExistentItem")
    assert b"No matching expenses" in empty_res.data
    assert b"Clear Filters" in empty_res.data


def test_filter_and_sort_controls_rendered_on_all_three_pages(client, auth_helpers):
    auth_helpers["register"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    token = auth_helpers["get_csrf"]()

    for path in ("/expenses", "/income", "/transactions"):
        res = client.get(path)
        assert res.status_code == 200
        assert b"style.css?v=" in res.data, f"Missing CSS cache-buster on {path}"
        assert b"filter-panel-card" in res.data, f"Missing filter panel card on {path}"
        for expected in (
            b'name="q"',
            b'name="category_id"',
            b'name="payment_method"',
            b'name="date_from"',
            b'name="date_to"',
            b'name="sort"',
            b'value="date_desc"',
            b'value="date_asc"',
            b'value="amount_desc"',
            b'value="amount_asc"',
            b'value="title_asc"',
            b"Apply Filters",
            b"Reset",
        ):
            assert expected in res.data, f"Missing {expected!r} on {path}"

    # Verify /transactions also renders the Type filter
    tx_res = client.get("/transactions")
    assert b'name="type"' in tx_res.data

    # Verify served stylesheet contains active filter panel styles
    css_res = client.get("/static/css/style.css")
    assert css_res.status_code == 200
    assert b".filter-panel-card" in css_res.data
    assert b".filter-bar" in css_res.data
    assert b"color-scheme: dark" in css_res.data

    # Verify /income payment_method filter and title_asc sort actually work
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "income",
            "title": "Zeta Bonus",
            "amount": "2000",
            "category_id": salary_id,
            "tx_date": "2026-12-02",
            "payment_method": "Bank Transfer",
        },
        follow_redirects=True,
    )
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": "income",
            "title": "Alpha Cashback",
            "amount": "500",
            "category_id": salary_id,
            "tx_date": "2026-12-03",
            "payment_method": "UPI",
        },
        follow_redirects=True,
    )

    inc_pay = client.get("/income?payment_method=UPI")
    assert b"Alpha Cashback" in inc_pay.data
    assert b"Zeta Bonus" not in inc_pay.data

    inc_sort = client.get("/income?sort=title_asc")
    assert inc_sort.data.index(b"Alpha Cashback") < inc_sort.data.index(b"Zeta Bonus")

    inc_empty = client.get("/income?q=NoSuchIncome")
    assert b"No matching income entries" in inc_empty.data
    assert b"Clear Filters" in inc_empty.data
