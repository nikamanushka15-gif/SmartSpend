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
