"""Tests for Phase 4A: AI Financial Assistant (mocked Gemini, PII safety, fallback, rate limiting)."""

from datetime import date
from unittest.mock import MagicMock, patch

from app.services.assistant import rate_limiter


def _today():
    return date.today().isoformat()


def _prev_month_date():
    today = date.today()
    prev = date(today.year - 1, 12, 10) if today.month == 1 else date(today.year, today.month - 1, 10)
    return prev.isoformat()


def _add_tx(client, token, tx_type, title, amount, category_id, tx_date, notes=""):
    return client.post(
        "/transactions/add",
        data={
            "csrf_token": token,
            "type": tx_type,
            "title": title,
            "amount": str(amount),
            "category_id": category_id,
            "tx_date": tx_date,
            "payment_method": "UPI",
            "notes": notes,
            "next": "/transactions",
        },
        follow_redirects=True,
    )


def _ask(client, token, question):
    return client.post(
        "/api/assistant/ask",
        json={"question": question},
        headers={"X-CSRF-Token": token},
    )


def test_assistant_auth_csrf_and_no_key_exposure(client, app, auth_helpers):
    rate_limiter.reset()
    # Unauthenticated GET redirects to login
    assert client.get("/assistant").status_code == 302
    # Unauthenticated POST without CSRF is rejected by global CSRF guard (403)
    assert client.post("/api/assistant/ask", json={"question": "Hello?"}).status_code == 403
    # Unauthenticated POST with a valid session CSRF token returns 401 from @login_required
    anon_tok = auth_helpers["get_csrf"]("/login")
    assert client.post("/api/assistant/ask", json={"question": "Hello?"}, headers={"X-CSRF-Token": anon_tok}).status_code == 401

    app.config["GEMINI_API_KEY"] = "super-secret-never-expose-key"
    auth_helpers["register"](full_name="Secret User", email="secret@example.com", password="Password1")

    # Missing CSRF returns 403
    assert client.post("/api/assistant/ask", json={"question": "How much did I spend?"}).status_code == 403

    # API key must NEVER appear in rendered HTML or JS
    html = client.get("/assistant").data.decode("utf-8")
    js = client.get("/static/js/assistant.js").data.decode("utf-8")
    assert "super-secret-never-expose-key" not in html
    assert "super-secret-never-expose-key" not in js


def test_assistant_fallback_without_api_key_and_all_intents(client, app, auth_helpers):
    rate_limiter.reset()
    app.config["GEMINI_API_KEY"] = ""
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]("/assistant")
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    month = date.today().strftime("%Y-%m")

    _add_tx(client, token, "income", "Monthly Pay", "20000", salary_id, _today())
    _add_tx(client, token, "expense", "Prev Groceries", "2000", food_id, _prev_month_date())
    _add_tx(client, token, "expense", "Current Groceries", "4500", food_id, _today())
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Food Cap", "category_id": food_id, "period_month": month, "amount": "5000"},
    )
    client.post(
        "/savings/add",
        data={"csrf_token": token, "name": "Laptop Fund", "target_amount": "50000"},
    )

    # Spend this month
    r_spend = _ask(client, token, "How much did I spend this month?").get_json()
    assert r_spend["mode"] == "fallback"
    assert "GEMINI_API_KEY is not configured" in r_spend["fallback_reason"]
    assert "4,500.00" in r_spend["answer"]

    # Highest spending category
    r_top = _ask(client, token, "What is my highest spending category?").get_json()
    assert "Food" in r_top["answer"]
    assert "100.0%" in r_top["answer"]

    # Compare with last month (4500 vs 2000 -> 125.0% higher)
    r_cmp = _ask(client, token, "Compare my expenses with last month.").get_json()
    assert "125.0%" in r_cmp["answer"]
    assert "higher" in r_cmp["answer"]

    # Savings
    r_sav = _ask(client, token, "How much money did I save?").get_json()
    assert "15,500.00" in r_sav["answer"]

    # Budget
    r_bud = _ask(client, token, "Am I following my budget?").get_json()
    assert "Food Cap" in r_bud["answer"]
    assert "90.0%" in r_bud["answer"]

    # Monthly summary
    r_sum = _ask(client, token, "Give me a monthly financial summary.").get_json()
    assert "Calculated Facts:" in r_sum["answer"]
    assert "Suggestions:" in r_sum["answer"]

    # Savings goals
    r_goal = _ask(client, token, "How are my savings goals doing?").get_json()
    assert "Laptop Fund" in r_goal["answer"]


def test_assistant_mocked_gemini_pii_isolation_and_failure_fallback(client, app, auth_helpers):
    rate_limiter.reset()
    app.config["GEMINI_API_KEY"] = "mock-gemini-key-xyz"
    app.config["GEMINI_MODEL"] = "gemini-3.5-flash-lite"

    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")

    # Alice creates private data that MUST NEVER leak into Bob's Gemini prompt
    auth_helpers["register"](full_name="Alice PrivateName", email="alice4a@example.com", password="Password1")
    tok_a = auth_helpers["get_csrf"]()
    _add_tx(client, tok_a, "expense", "Alice Secret Yacht", "98765", food_id, _today(), notes="ALICE_SECRET_NOTE")
    auth_helpers["logout"]()

    # Bob registers with distinctive PII & notes
    auth_helpers["register"](full_name="Bob UniqueFullName", email="bob.unique.pii@example.com", password="Password1")
    tok_b = auth_helpers["get_csrf"]()
    _add_tx(client, tok_b, "income", "Bob Stipend", "12000", salary_id, _today(), notes="PRIVATE_TX_NOTE_123")
    _add_tx(client, tok_b, "expense", "Bob Lunch", "3000", food_id, _today(), notes="PRIVATE_TX_NOTE_456")

    captured = {}

    def fake_generate_content(*, model, contents, config):
        captured["model"] = model
        captured["contents"] = contents
        captured["system_instruction"] = config.system_instruction
        resp = MagicMock()
        resp.text = "Calculated Facts:\n- You spent ₹3,000.00 this month.\n\nSuggestions:\n- Great savings rate!"
        return resp

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = fake_generate_content

    with patch("google.genai.Client", return_value=fake_client) as mock_client_cls:
        res = _ask(client, tok_b, "How much did I spend this month?")
        assert res.status_code == 200
        data = res.get_json()
        assert data["mode"] == "gemini"
        assert data["provider"] == "gemini"
        assert data["model"] == "gemini-3.5-flash-lite"
        assert data["fallback_reason"] is None
        assert "₹3,000.00" in data["answer"]

        # Verify API key passed only to backend SDK Client
        mock_client_cls.assert_called_once()
        assert mock_client_cls.call_args.kwargs["api_key"] == "mock-gemini-key-xyz"

        # Verify NO PII and NO other user's data entered the prompt
        sent = captured["contents"]
        assert "12000" in sent
        assert "3000" in sent
        assert "bob.unique.pii@example.com" not in sent
        assert "Bob UniqueFullName" not in sent
        assert "Password1" not in sent
        assert "PRIVATE_TX_NOTE_123" not in sent
        assert "PRIVATE_TX_NOTE_456" not in sent
        assert "98765" not in sent
        assert "Alice Secret Yacht" not in sent
        assert "ALICE_SECRET_NOTE" not in sent

    # Now simulate Gemini API failure -> must gracefully fall back WITHOUT leaking error/key
    failing_client = MagicMock()
    failing_client.models.generate_content.side_effect = RuntimeError("upstream leak mock-gemini-key-xyz")
    with patch("google.genai.Client", return_value=failing_client):
        res_fail = _ask(client, tok_b, "How much did I spend this month?")
        assert res_fail.status_code == 200
        fail_data = res_fail.get_json()
        assert fail_data["mode"] == "fallback"
        assert "unavailable" in fail_data["fallback_reason"].lower()
        assert "3,000.00" in fail_data["answer"]
        assert "mock-gemini-key-xyz" not in str(fail_data)
        assert "upstream leak" not in str(fail_data)


def test_assistant_input_limits_and_rate_limiting(client, app, auth_helpers):
    rate_limiter.reset()
    app.config["GEMINI_API_KEY"] = ""
    app.config["ASSISTANT_RATE_LIMIT_PER_MIN"] = 2

    auth_helpers["register"](full_name="Rate User1", email="rate1@example.com", password="Password1")
    tok1 = auth_helpers["get_csrf"]()

    # Empty / too short / too long rejected with 400
    assert _ask(client, tok1, "").status_code == 400
    assert _ask(client, tok1, "a").status_code == 400
    assert _ask(client, tok1, "x" * 501).status_code == 400

    # First 2 valid requests succeed, 3rd returns HTTP 429 with Retry-After
    assert _ask(client, tok1, "How much did I spend?").status_code == 200
    assert _ask(client, tok1, "What is my summary?").status_code == 200
    r3 = _ask(client, tok1, "Tell me about my savings")
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers

    # Rate limit is isolated per user
    auth_helpers["logout"]()
    auth_helpers["register"](full_name="Rate User2", email="rate2@example.com", password="Password1")
    tok2 = auth_helpers["get_csrf"]()
    assert _ask(client, tok2, "How much did I spend?").status_code == 200
