"""Tests for monthly amount needed calculations and display on Savings Goals."""

from datetime import date, timedelta
from decimal import Decimal

from app.services.savings import compute_monthly_amount_needed


def test_monthly_amount_needed_math_and_rounding():
    ref = date(2026, 12, 1)
    # 90 days -> ceil(90 / 30.4375) = 3 months; 1000 / 3 = 333.333... -> rounded UP to 333.34
    target = (ref + timedelta(days=90)).isoformat()
    res = compute_monthly_amount_needed(Decimal("1000.00"), target, completed=False, ref_date=ref)
    assert res["months_left"] == 3
    assert res["days_left"] == 90
    assert res["monthly_amount_needed"] == 333.34
    assert res["deadline_status"] == "on_track"


def test_monthly_amount_needed_edge_cases():
    ref = date(2026, 12, 1)

    # Completed goal
    done = compute_monthly_amount_needed(0, "2027-06-01", completed=True, ref_date=ref)
    assert done["monthly_amount_needed"] == 0.0
    assert done["deadline_status"] == "completed"

    # No deadline
    none_res = compute_monthly_amount_needed(5000, "", completed=False, ref_date=ref)
    assert none_res["monthly_amount_needed"] is None
    assert none_res["months_left"] is None
    assert none_res["deadline_status"] == "no_deadline"

    # Overdue
    past = (ref - timedelta(days=5)).isoformat()
    overdue = compute_monthly_amount_needed(2500, past, completed=False, ref_date=ref)
    assert overdue["monthly_amount_needed"] == 2500.0
    assert overdue["months_left"] == 0
    assert overdue["days_left"] == -5
    assert overdue["deadline_status"] == "overdue"

    # Due today
    today_res = compute_monthly_amount_needed(1200, ref.isoformat(), completed=False, ref_date=ref)
    assert today_res["monthly_amount_needed"] == 1200.0
    assert today_res["months_left"] == 1
    assert today_res["deadline_status"] == "due_today"

    # Due soon (20 days left -> 1 month)
    soon = (ref + timedelta(days=20)).isoformat()
    soon_res = compute_monthly_amount_needed(800, soon, completed=False, ref_date=ref)
    assert soon_res["monthly_amount_needed"] == 800.0
    assert soon_res["months_left"] == 1
    assert soon_res["deadline_status"] == "due_soon"

    # Leap-year span (2028 is leap year)
    leap_ref = date(2028, 1, 1)
    leap_target = date(2028, 3, 1).isoformat()  # 60 days (Jan 31 + Feb 29)
    leap_res = compute_monthly_amount_needed(1000, leap_target, completed=False, ref_date=leap_ref)
    assert leap_res["days_left"] == 60
    assert leap_res["months_left"] == 2
    assert leap_res["monthly_amount_needed"] == 500.0


def test_savings_page_renders_monthly_needed_and_statuses(client, auth_helpers):
    auth_helpers["register"](full_name="Saver", email="saver@example.com")
    csrf = auth_helpers["get_csrf"]("/savings")

    today = date.today()
    future_date = (today + timedelta(days=90)).isoformat()
    overdue_date = (today - timedelta(days=3)).isoformat()

    # Goal 1: future deadline -> shows Monthly needed
    client.post(
        "/savings/add",
        data={
            "csrf_token": csrf,
            "name": "Laptop Fund",
            "target_amount": "9000",
            "target_date": future_date,
        },
        follow_redirects=True,
    )
    # Goal 2: overdue deadline -> shows Deadline passed
    client.post(
        "/savings/add",
        data={
            "csrf_token": csrf,
            "name": "Bike Service",
            "target_amount": "2000",
            "target_date": overdue_date,
        },
        follow_redirects=True,
    )
    # Goal 3: no deadline -> shows prompt to set target date
    client.post(
        "/savings/add",
        data={
            "csrf_token": csrf,
            "name": "Rainy Day",
            "target_amount": "5000",
            "target_date": "",
        },
        follow_redirects=True,
    )

    resp = client.get("/savings")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Monthly needed:" in html
    assert "3,000.00/mo" in html
    assert "Deadline passed (3 days ago)" in html
    assert "Set a target date to see the monthly amount needed." in html
