"""Tests for Phase 5 features: Pocket Money Mode, Can I Buy This, and Price Watch."""

from datetime import date

from app.services.budgets import compute_pocket_money, current_period_month


def test_pocket_money_math_and_edge_cases():
    # Normal mid-month: 31-day month, day 22 -> 10 days left including today
    budgets = [{"is_overall": True, "name": "Monthly", "budget_amount": 10000.0, "spent": 6666.66}]
    pm = compute_pocket_money(budgets, period_month="2026-12", ref_date=date(2026, 12, 22))
    assert pm["status"] == "ok"
    assert pm["days_left"] == 10
    assert pm["remaining"] == 3333.34
    assert pm["safe_daily_spend"] == 333.33  # ROUND_DOWN avoids overspending paise

    # Last day of month -> days_left = 1 (includes today!)
    pm_last = compute_pocket_money(
        [{"is_overall": True, "name": "Monthly", "budget_amount": 5000.0, "spent": 4500.0}],
        period_month="2026-12",
        ref_date=date(2026, 12, 31),
    )
    assert pm_last["days_left"] == 1
    assert pm_last["safe_daily_spend"] == 500.0

    # Leap-year Feb 1st -> 29 days left
    pm_leap = compute_pocket_money(
        [{"is_overall": True, "name": "Monthly", "budget_amount": 2900.0, "spent": 0.0}],
        period_month="2028-02",
        ref_date=date(2028, 2, 1),
    )
    assert pm_leap["days_left"] == 29
    assert pm_leap["safe_daily_spend"] == 100.0

    # No overall budget (category budget only)
    pm_none = compute_pocket_money(
        [{"is_overall": False, "name": "Food", "budget_amount": 3000.0, "spent": 500.0}],
        period_month="2026-12",
        ref_date=date(2026, 12, 15),
    )
    assert pm_none["status"] == "no_budget"
    assert pm_none["safe_daily_spend"] is None

    # Overspent
    pm_over = compute_pocket_money(
        [{"is_overall": True, "name": "Monthly", "budget_amount": 5000.0, "spent": 5750.25}],
        period_month="2026-12",
        ref_date=date(2026, 12, 20),
    )
    assert pm_over["status"] == "overspent"
    assert pm_over["safe_daily_spend"] == 0.0
    assert pm_over["overspent_by"] == 750.25

    # Exhausted exactly
    pm_zero = compute_pocket_money(
        [{"is_overall": True, "name": "Monthly", "budget_amount": 5000.0, "spent": 5000.0}],
        period_month="2026-12",
        ref_date=date(2026, 12, 20),
    )
    assert pm_zero["status"] == "exhausted"
    assert pm_zero["safe_daily_spend"] == 0.0

    # Past month & future month
    pm_past = compute_pocket_money(
        [{"is_overall": True, "name": "Monthly", "budget_amount": 5000.0, "spent": 2000.0}],
        period_month="2026-11",
        ref_date=date(2026, 12, 20),
    )
    assert pm_past["status"] == "past_month"
    assert pm_past["safe_daily_spend"] is None
    assert pm_past["days_left"] == 0

    pm_future = compute_pocket_money(
        [{"is_overall": True, "name": "Monthly", "budget_amount": 3100.0, "spent": 0.0}],
        period_month="2027-01",
        ref_date=date(2026, 12, 20),
    )
    assert pm_future["status"] == "ok"
    assert pm_future["days_left"] == 31
    assert pm_future["safe_daily_spend"] == 100.0


def test_pocket_money_ui_states_and_user_isolation(client, auth_helpers):
    month = current_period_month()
    today = date.today().isoformat()
    food_id = auth_helpers["get_category_id"]("Food", "expense")

    # Alice: no overall budget initially
    auth_helpers["register"](email="pm_alice@example.com")
    token_a = auth_helpers["get_csrf"]()
    dash_no_budget = client.get("/").data.decode("utf-8")
    assert "Pocket Money Mode" in dash_no_budget
    assert "Set Overall Budget" in dash_no_budget
    assert "No Overall Budget" in client.get("/budgets").data.decode("utf-8")

    # Alice adds overall budget + overspends it
    client.post(
        "/budgets/add",
        data={"csrf_token": token_a, "name": "Alice Monthly", "category_id": "", "period_month": month, "amount": "1000"},
    )
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token_a,
            "type": "expense",
            "title": "Big Bill",
            "amount": "1250",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "UPI",
        },
    )
    dash_over = client.get("/").data.decode("utf-8")
    assert "Overspent by" in dash_over
    assert "250.00" in dash_over

    # Bob is completely isolated from Alice's budget & overspending
    auth_helpers["logout"]()
    auth_helpers["register"](email="pm_bob@example.com")
    bob_dash = client.get("/").data.decode("utf-8")
    assert "Set Overall Budget" in bob_dash
    assert "Overspent by" not in bob_dash


def test_can_i_buy_this_impacts_validation_and_user_isolation(client, app, auth_helpers):
    from app.db import get_db

    month = current_period_month()
    today = date.today().isoformat()
    food_id = auth_helpers["get_category_id"]("Food", "expense")

    auth_helpers["register"](email="cib_alice@example.com")
    token_a = auth_helpers["get_csrf"]("/budgets")

    # Add private category for Alice to test cross-user isolation
    client.post(
        "/categories/add",
        data={"csrf_token": token_a, "name": "AliceSecretCat", "kind": "expense", "color": "#112233"},
    )
    with app.app_context():
        alice_cat_id = get_db().execute(
            "SELECT id FROM categories WHERE name = 'AliceSecretCat'"
        ).fetchone()["id"]

    # No budgets yet -> honest no_budget verdict
    r_none = client.post(
        "/api/budgets/can-i-buy",
        json={"price": "500", "category_id": str(food_id), "period_month": month},
        headers={"X-CSRF-Token": token_a},
    )
    assert r_none.status_code == 200
    assert r_none.get_json()["verdict"] == "no_budget"

    # Invalid prices rejected
    for bad_price in ("0", "-100", "abc", ""):
        rb = client.post(
            "/api/budgets/can-i-buy",
            json={"price": bad_price, "period_month": month},
            headers={"X-CSRF-Token": token_a},
        )
        assert rb.status_code == 400

    # Set Overall=10000, Food=1000, spent=500 on Food
    client.post(
        "/budgets/add",
        data={"csrf_token": token_a, "name": "Overall", "category_id": "", "period_month": month, "amount": "10000"},
    )
    client.post(
        "/budgets/add",
        data={"csrf_token": token_a, "name": "Food Cap", "category_id": food_id, "period_month": month, "amount": "1000"},
    )
    client.post(
        "/transactions/add",
        data={
            "csrf_token": token_a,
            "type": "expense",
            "title": "Lunch",
            "amount": "500",
            "category_id": food_id,
            "tx_date": today,
            "payment_method": "UPI",
        },
    )

    # Affordable (both < 80%)
    r_ok = client.post(
        "/api/budgets/can-i-buy",
        json={"price": "200", "category_id": str(food_id), "period_month": month},
        headers={"X-CSRF-Token": token_a},
    ).get_json()
    assert r_ok["verdict"] == "affordable"
    assert r_ok["category_impact"]["after_spent"] == 700.0
    assert r_ok["overall_impact"]["after_spent"] == 700.0
    assert r_ok["daily_spend_after"] <= r_ok["daily_spend_before"]

    # Caution (hits exact 80% on Food, overall still 8%)
    r_warn = client.post(
        "/api/budgets/can-i-buy",
        json={"price": "300", "category_id": str(food_id), "period_month": month},
        headers={"X-CSRF-Token": token_a},
    ).get_json()
    assert r_warn["verdict"] == "caution"
    assert r_warn["category_impact"]["after_status"] == "warning"
    assert r_warn["overall_impact"]["after_status"] == "ok"

    # Over budget (exceeds Food while overall stays under limit)
    r_over = client.post(
        "/api/budgets/can-i-buy",
        json={"price": "700", "category_id": str(food_id), "period_month": month},
        headers={"X-CSRF-Token": token_a},
    ).get_json()
    assert r_over["verdict"] == "over_budget"
    assert r_over["category_impact"]["over_by"] == 200.0
    assert r_over["overall_impact"]["after_status"] == "ok"

    # Cross-user isolation: Bob cannot query Alice's private category or budgets
    auth_helpers["logout"]()
    auth_helpers["register"](email="cib_bob@example.com")
    token_b = auth_helpers["get_csrf"]("/budgets")
    r_priv = client.post(
        "/api/budgets/can-i-buy",
        json={"price": "100", "category_id": str(alice_cat_id), "period_month": month},
        headers={"X-CSRF-Token": token_b},
    )
    assert r_priv.status_code == 404
    r_bob = client.post(
        "/api/budgets/can-i-buy",
        json={"price": "100", "category_id": str(food_id), "period_month": month},
        headers={"X-CSRF-Token": token_b},
    ).get_json()
    assert r_bob["verdict"] == "no_budget"
    assert r_bob["category_impact"] is None
    assert r_bob["overall_impact"] is None
