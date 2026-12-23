"""Tests for Phase 4D: Meta WhatsApp Cloud API webhook & chat assistant."""

from datetime import date, timedelta
import hashlib
import hmac
import json
import sqlite3
from unittest.mock import MagicMock, patch

import requests

from app.db import get_db, run_migrations
from app.services.whatsapp import (
    get_whatsapp_preferences,
    to_plain_short_text,
    whatsapp_chat_rate_limiter,
)

APP_SECRET = "test-meta-app-secret-never-leak"
VERIFY_TOKEN = "test-verify-token-123"


def _configure_webhook(app, include_cloud_creds: bool = True):
    whatsapp_chat_rate_limiter.reset()
    app.config["WHATSAPP_VERIFY_TOKEN"] = VERIFY_TOKEN
    app.config["WHATSAPP_APP_SECRET"] = APP_SECRET
    app.config["WHATSAPP_CHAT_RATE_LIMIT_PER_MIN"] = 10
    app.config["WHATSAPP_CHAT_MAX_MESSAGE_LEN"] = 500
    app.config["WHATSAPP_CHAT_MAX_REPLY_LEN"] = 1000
    app.config["GEMINI_API_KEY"] = ""
    if include_cloud_creds:
        app.config["WHATSAPP_ACCESS_TOKEN"] = "meta-chat-token-never-leak"
        app.config["WHATSAPP_PHONE_NUMBER_ID"] = "987654321098765"
        app.config["WHATSAPP_API_VERSION"] = "v27.0"
    else:
        app.config["WHATSAPP_ACCESS_TOKEN"] = ""
        app.config["WHATSAPP_PHONE_NUMBER_ID"] = ""


def _sign(raw_body: bytes, secret: str = APP_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _incoming_payload(sender: str, msg_id: str, text: str) -> bytes:
    obj = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": [
                                {
                                    "from": sender,
                                    "id": msg_id,
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    return json.dumps(obj).encode("utf-8")


def _meta_ok(msg_id: str = "wamid.reply1"):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"messages": [{"id": msg_id}]}
    return resp


def _seed_linked_user_with_data(app, email: str, phone: str):
    today = date.today()
    first_this = today.replace(day=1)
    prev_month_day = (first_this - timedelta(days=5)).isoformat()
    today_iso = today.isoformat()
    ym = today_iso[:7]

    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()["id"]
        food = db.execute("SELECT id FROM categories WHERE name = 'Food' AND is_default = 1").fetchone()["id"]
        travel = db.execute("SELECT id FROM categories WHERE name = 'Travel' AND is_default = 1").fetchone()["id"]

        db.execute(
            """
            INSERT INTO whatsapp_preferences
                (user_id, phone_number, is_verified, verified_at, opted_in, opted_in_at,
                 daily_summary, budget_80, budget_exceeded, recurring_reminder)
            VALUES (?, ?, 1, datetime('now'), 1, datetime('now'), 1, 1, 1, 1)
            """,
            (uid, phone),
        )
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_id, category_name, tx_date, payment_method)
            VALUES (?, 'expense', 'Secret Groceries', 4200, ?, 'Food', ?, 'UPI')
            """,
            (uid, food, today_iso),
        )
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_id, category_name, tx_date, payment_method)
            VALUES (?, 'expense', 'Bus Pass', 800, ?, 'Travel', ?, 'UPI')
            """,
            (uid, travel, today_iso),
        )
        db.execute(
            """
            INSERT INTO transactions (user_id, type, title, amount, category_id, category_name, tx_date, payment_method)
            VALUES (?, 'expense', 'Last Month Rent', 2500, ?, 'Food', ?, 'UPI')
            """,
            (uid, food, prev_month_day),
        )
        db.execute(
            "INSERT INTO budgets (user_id, category_id, name, period_month, amount) VALUES (?, ?, 'Food Cap', ?, 5000)",
            (uid, food, ym),
        )
        db.commit()
        return uid


def test_webhook_get_verification_handshake(client, app):
    # Reject when verify token is missing
    app.config["WHATSAPP_VERIFY_TOKEN"] = ""
    r_missing = client.get("/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=abc&hub.challenge=999")
    assert r_missing.status_code == 403

    _configure_webhook(app)
    r_bad = client.get("/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=999")
    assert r_bad.status_code == 403

    r_ok = client.get(f"/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token={VERIFY_TOKEN}&hub.challenge=chal_789")
    assert r_ok.status_code == 200
    assert r_ok.data.decode("utf-8") == "chal_789"
    assert r_ok.mimetype == "text/plain"


def test_webhook_post_rejects_invalid_or_missing_signature(client, app):
    raw = _incoming_payload("919876543210", "wamid.sig1", "hi")

    # Missing app secret -> 403
    app.config["WHATSAPP_APP_SECRET"] = ""
    r1 = client.post("/webhooks/whatsapp", data=raw, content_type="application/json")
    assert r1.status_code == 403

    _configure_webhook(app)
    # Missing signature header -> 403
    r2 = client.post("/webhooks/whatsapp", data=raw, content_type="application/json")
    assert r2.status_code == 403

    # Wrong signature -> 403
    r3 = client.post(
        "/webhooks/whatsapp",
        data=raw,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _sign(raw, secret="wrong-secret")},
    )
    assert r3.status_code == 403


def test_webhook_unlinked_number_never_leaks_financial_data(client, app, auth_helpers):
    _configure_webhook(app)
    auth_helpers["register"](email="owner@example.com")
    _seed_linked_user_with_data(app, "owner@example.com", "919111111111")

    raw = _incoming_payload("919222222222", "wamid.unlinked1", "How much did I spend this month?")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok("wamid.out1")) as mock_post:
        res = client.post(
            "/webhooks/whatsapp",
            data=raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(raw)},
        )
        assert res.status_code == 200
        assert res.get_json()["results"][0]["status"] == "unlinked"
        assert mock_post.call_count == 1
        sent_body = mock_post.call_args.kwargs["json"]["text"]["body"]
        assert "SmartSpend Settings" in sent_body
        # Zero financial data leaked!
        assert "4,200" not in sent_body
        assert "5,000" not in sent_body
        assert "Food" not in sent_body


def test_webhook_linked_user_answers_duplicates_and_markdown_stripping(client, app, auth_helpers):
    _configure_webhook(app)
    auth_helpers["register"](email="chat@example.com")
    _seed_linked_user_with_data(app, "chat@example.com", "919333333333")

    # Verify plain-text helper strips markdown and enforces max length
    cleaned = to_plain_short_text("### **Summary**\nSpent `₹500` on [Food](https://x.com)\n\n\nNext", max_len=200)
    assert "**" not in cleaned and "`" not in cleaned and "###" not in cleaned
    assert "Food" in cleaned and "https://x.com" not in cleaned
    assert len(to_plain_short_text("word " * 400, max_len=150)) <= 150

    questions = [
        ("wamid.q1", "How much did I spend this month?", "5,000.00"),
        ("wamid.q2", "What is my highest category?", "Food"),
        ("wamid.q3", "Compare my expenses with last month", "2,500.00"),
        ("wamid.q4", "What is my budget status?", "warning"),
    ]
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok("wamid.r")) as mock_post:
        for mid, text, expected in questions:
            raw = _incoming_payload("919333333333", mid, text)
            res = client.post(
                "/webhooks/whatsapp",
                data=raw,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign(raw)},
            )
            assert res.status_code == 200
            assert res.get_json()["results"][0]["status"] == "answered"
            payload = mock_post.call_args.kwargs["json"]
            assert payload["type"] == "text"
            assert payload["to"] == "919333333333"
            assert expected in payload["text"]["body"]

        # Duplicate message ID must be ignored (no extra API call)
        dup_raw = _incoming_payload("919333333333", "wamid.q1", "How much did I spend this month?")
        dup_res = client.post(
            "/webhooks/whatsapp",
            data=dup_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(dup_raw)},
        )
        assert dup_res.status_code == 200
        assert dup_res.get_json()["results"][0]["status"] == "duplicate"
        assert mock_post.call_count == 4


def test_webhook_stop_opt_out_rate_limit_and_missing_creds(client, app, auth_helpers):
    _configure_webhook(app)
    auth_helpers["register"](email="stop@example.com")
    uid = _seed_linked_user_with_data(app, "stop@example.com", "919444444444")

    # Send "STOP" -> turns off opted_in & all alert toggles
    stop_raw = _incoming_payload("919444444444", "wamid.stop1", "  STOP  ")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok("wamid.stop_r")) as mock_post:
        res = client.post(
            "/webhooks/whatsapp",
            data=stop_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(stop_raw)},
        )
        assert res.status_code == 200
        assert res.get_json()["results"][0]["status"] == "opted_out"
        assert "turned off" in mock_post.call_args.kwargs["json"]["text"]["body"].lower()

    with app.app_context():
        prefs = get_whatsapp_preferences(get_db(), uid)
        assert prefs["opted_in"] is False
        assert prefs["daily_summary"] is False
        assert prefs["budget_80"] is False

    # Follow-up question after STOP must NOT leak any financial data
    after_raw = _incoming_payload("919444444444", "wamid.after1", "What did I spend?")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok("wamid.after_r")) as mock_post:
        res = client.post(
            "/webhooks/whatsapp",
            data=after_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(after_raw)},
        )
        assert res.get_json()["results"][0]["status"] == "unlinked"
        assert "4,200" not in mock_post.call_args.kwargs["json"]["text"]["body"]

    # Rate limiting per number
    app.config["WHATSAPP_CHAT_RATE_LIMIT_PER_MIN"] = 2
    whatsapp_chat_rate_limiter.reset()
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        for idx in range(2):
            raw = _incoming_payload("919555555555", f"wamid.rl{idx}", "hi")
            client.post("/webhooks/whatsapp", data=raw, content_type="application/json", headers={"X-Hub-Signature-256": _sign(raw)})
        raw3 = _incoming_payload("919555555555", "wamid.rl3", "hi")
        r3 = client.post("/webhooks/whatsapp", data=raw3, content_type="application/json", headers={"X-Hub-Signature-256": _sign(raw3)})
        assert r3.get_json()["results"][0]["status"] == "rate_limited"

    # API send failure handled gracefully & missing creds show not_connected
    whatsapp_chat_rate_limiter.reset()
    with patch("app.services.whatsapp.requests.post", side_effect=requests.Timeout("timeout")):
        rf = _incoming_payload("919666666666", "wamid.fail1", "hi")
        res_fail = client.post("/webhooks/whatsapp", data=rf, content_type="application/json", headers={"X-Hub-Signature-256": _sign(rf)})
        assert res_fail.status_code == 200
        assert res_fail.get_json()["results"][0]["delivery_status"] == "failed"

    _configure_webhook(app, include_cloud_creds=False)
    with patch("app.services.whatsapp.requests.post") as mock_post:
        rn = _incoming_payload("919777777777", "wamid.nc1", "hi")
        res_nc = client.post("/webhooks/whatsapp", data=rn, content_type="application/json", headers={"X-Hub-Signature-256": _sign(rn)})
        assert res_nc.status_code == 200
        assert res_nc.get_json()["results"][0]["status"] == "not_connected"
        mock_post.assert_not_called()

    # Settings UI shows webhook status honestly when missing
    app.config["WHATSAPP_VERIFY_TOKEN"] = ""
    html = client.get("/settings").data.decode("utf-8")
    assert "Not connected" in html


def test_safe_migration_v6_preserves_delivery_log(tmp_path):
    db_file = tmp_path / "legacy_v5.db"
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT, email TEXT UNIQUE, password_hash TEXT);
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER);
        CREATE TABLE user_settings (user_id INTEGER PRIMARY KEY, currency TEXT DEFAULT 'INR', date_format TEXT DEFAULT 'YYYY-MM-DD', theme TEXT DEFAULT 'dark');
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE whatsapp_delivery_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            alert_type TEXT NOT NULL CHECK (alert_type IN ('verification_otp','daily_summary','budget_80','budget_exceeded','recurring_reminder')),
            template_name TEXT NOT NULL,
            recipient_masked TEXT NOT NULL,
            dedup_key TEXT,
            status TEXT NOT NULL CHECK (status IN ('pending','sent','failed','not_connected','skipped')),
            provider_message_id TEXT,
            http_status INTEGER,
            error_message TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO schema_migrations (version, name) VALUES (1,'v1'),(2,'v2'),(3,'v3'),(4,'v4'),(5,'v5');
        INSERT INTO users (full_name, email, password_hash) VALUES ('U1', 'u1@example.com', 'h');
        INSERT INTO whatsapp_delivery_log (user_id, alert_type, template_name, recipient_masked, status)
        VALUES (1, 'daily_summary', 'smartspend_daily_summary', '******3210', 'sent');
        """
    )
    conn.commit()

    applied = run_migrations(conn)
    assert "6:phase4d_whatsapp_chat_webhook" in applied
    assert conn.execute("SELECT COUNT(*) FROM whatsapp_delivery_log").fetchone()[0] == 1
    # Verify 'chat_reply' with NULL user_id is now accepted
    conn.execute(
        """
        INSERT INTO whatsapp_delivery_log (user_id, alert_type, template_name, recipient_masked, status)
        VALUES (NULL, 'chat_reply', 'session_text_reply', '******9999', 'sent')
        """
    )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM whatsapp_delivery_log").fetchone()[0] == 2
    assert conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='whatsapp_processed_messages'").fetchone() is not None
    conn.close()


def test_notifications_page_shows_real_whatsapp_status_and_user_isolation(client, app, auth_helpers):
    # 1. Missing credentials -> honest Not connected + Settings link, no stale Phase 4/Twilio copy
    _configure_webhook(app, include_cloud_creds=False)
    auth_helpers["register"](email="wa_a@example.com")
    html_nc = client.get("/notifications").data.decode("utf-8")
    assert "planned for Phase 4" not in html_nc
    assert "Twilio" not in html_nc
    assert "Not connected" in html_nc
    assert "/settings#whatsapp-section" in html_nc

    # 2. Connected + User A verified & opted in -> shows Active + masked phone
    _configure_webhook(app, include_cloud_creds=True)
    _seed_linked_user_with_data(app, "wa_a@example.com", "919888877766")
    html_a = client.get("/notifications").data.decode("utf-8")
    assert "Active" in html_a
    assert "7766" in html_a
    assert "919888877766" not in html_a
    assert "Configured" in html_a

    # 3. User B sees Not linked and NEVER sees User A's masked phone
    auth_helpers["logout"]()
    auth_helpers["register"](email="wa_b@example.com")
    html_b = client.get("/notifications").data.decode("utf-8")
    assert "Not linked" in html_b
    assert "7766" not in html_b

    # 4. Opted-out verified user sees Opted out status
    with app.app_context():
        db = get_db()
        uid_b = db.execute("SELECT id FROM users WHERE email = 'wa_b@example.com'").fetchone()["id"]
        db.execute(
            """
            INSERT INTO whatsapp_preferences (user_id, phone_number, is_verified, verified_at, opted_in)
            VALUES (?, '919123456789', 1, datetime('now'), 0)
            """,
            (uid_b,),
        )
        db.commit()
    html_b_optout = client.get("/notifications").data.decode("utf-8")
    assert "Opted out" in html_b_optout
    assert "6789" in html_b_optout


def test_connect_whatsapp_wa_me_link_one_time_expiry_stop_and_disconnect(client, app, auth_helpers):
    import hashlib
    import re
    from datetime import datetime, timedelta, timezone

    _configure_webhook(app, include_cloud_creds=True)
    app.config["WHATSAPP_BUSINESS_NUMBER"] = ""
    auth_helpers["register"](email="connect@example.com")
    csrf = auth_helpers["get_csrf"]("/settings")

    # 1. Missing business number -> honest not_connected, no fake wa.me URL
    r_missing = client.post("/settings/whatsapp/connect-link", data={"csrf_token": csrf}, follow_redirects=True)
    assert b"Not connected" in r_missing.data
    assert b"wa.me/" not in r_missing.data

    # 2. Configure business number & generate one-time wa.me link
    app.config["WHATSAPP_BUSINESS_NUMBER"] = "+91 90000 12345"
    r_gen = client.post("/settings/whatsapp/connect-link", data={"csrf_token": csrf}, follow_redirects=True)
    html = r_gen.data.decode("utf-8")
    assert "Open WhatsApp" in html
    m = re.search(r'href="(https://wa\.me/919000012345\?text=LINK%20(SS-[0-9A-F]{12}))"', html)
    assert m is not None
    code = m.group(2)

    # DB stores ONLY SHA-256 hash; account is NOT linked before user sends message
    with app.app_context():
        db = get_db()
        uid = db.execute("SELECT id FROM users WHERE email = 'connect@example.com'").fetchone()["id"]
        row = db.execute("SELECT code_hash, used_at FROM whatsapp_link_codes WHERE user_id = ?", (uid,)).fetchone()
        assert row["code_hash"] == hashlib.sha256(code.encode("utf-8")).hexdigest()
        assert row["used_at"] is None
        prefs = get_whatsapp_preferences(db, uid)
        assert prefs["is_verified"] is False
        assert prefs["opted_in"] is False

    # 3. Invalid code does NOT link
    bad_raw = _incoming_payload("919876500001", "wamid.badcode", "LINK SS-000000000000")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        r_bad = client.post(
            "/webhooks/whatsapp",
            data=bad_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(bad_raw)},
        )
        assert r_bad.get_json()["results"][0]["status"] == "invalid_link_code"

    # 4. Valid code sent from user's WhatsApp links & opts in that exact account
    ok_raw = _incoming_payload("919876500001", "wamid.linkok", f"link {code.lower()}")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok("wamid.link_r")) as mock_post:
        r_ok = client.post(
            "/webhooks/whatsapp",
            data=ok_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(ok_raw)},
        )
        assert r_ok.status_code == 200
        assert r_ok.get_json()["results"][0]["status"] == "linked"
        assert "linked and opted in" in mock_post.call_args.kwargs["json"]["text"]["body"].lower()

    with app.app_context():
        prefs = get_whatsapp_preferences(get_db(), uid)
        assert prefs["phone_number"] == "919876500001"
        assert prefs["is_verified"] is True
        assert prefs["opted_in"] is True

    # 5. Reusing the SAME code fails (one-time only!) and cannot hijack the account
    reuse_raw = _incoming_payload("919999988888", "wamid.reuse", f"LINK {code}")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        r_reuse = client.post(
            "/webhooks/whatsapp",
            data=reuse_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(reuse_raw)},
        )
        assert r_reuse.get_json()["results"][0]["status"] == "invalid_link_code"
    with app.app_context():
        assert get_whatsapp_preferences(get_db(), uid)["phone_number"] == "919876500001"

    # 6. STOP still opts out cleanly
    stop_raw = _incoming_payload("919876500001", "wamid.stop_after_link", "STOP")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        r_stop = client.post(
            "/webhooks/whatsapp",
            data=stop_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(stop_raw)},
        )
        assert r_stop.get_json()["results"][0]["status"] == "opted_out"
    with app.app_context():
        assert get_whatsapp_preferences(get_db(), uid)["opted_in"] is False

    # 7. Expired code rejected & Disconnect invalidates pending unused codes
    r_gen2 = client.post("/settings/whatsapp/connect-link", data={"csrf_token": csrf}, follow_redirects=True)
    code2 = re.search(r"LINK%20(SS-[0-9A-F]{12})", r_gen2.data.decode("utf-8")).group(1)
    with app.app_context():
        db = get_db()
        past = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
        db.execute("UPDATE whatsapp_link_codes SET expires_at = ? WHERE code_hash = ?", (past, hashlib.sha256(code2.encode()).hexdigest()))
        db.commit()
    exp_raw = _incoming_payload("919876500001", "wamid.exp", f"LINK {code2}")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        r_exp = client.post(
            "/webhooks/whatsapp",
            data=exp_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(exp_raw)},
        )
        assert r_exp.get_json()["results"][0]["status"] == "invalid_link_code"

    r_gen3 = client.post("/settings/whatsapp/connect-link", data={"csrf_token": csrf}, follow_redirects=True)
    code3 = re.search(r"LINK%20(SS-[0-9A-F]{12})", r_gen3.data.decode("utf-8")).group(1)
    client.post("/settings/whatsapp/disconnect", data={"csrf_token": csrf}, follow_redirects=True)
    disc_raw = _incoming_payload("919876500001", "wamid.afterdisc", f"LINK {code3}")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        r_disc = client.post(
            "/webhooks/whatsapp",
            data=disc_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(disc_raw)},
        )
        assert r_disc.get_json()["results"][0]["status"] == "invalid_link_code"


def test_connect_whatsapp_relinking_phone_clears_old_account(client, app, auth_helpers):
    import re

    _configure_webhook(app, include_cloud_creds=True)
    app.config["WHATSAPP_BUSINESS_NUMBER"] = "919000012345"

    # User A links phone
    auth_helpers["register"](email="old_owner@example.com")
    csrf_a = auth_helpers["get_csrf"]("/settings")
    html_a = client.post("/settings/whatsapp/connect-link", data={"csrf_token": csrf_a}, follow_redirects=True).data.decode()
    code_a = re.search(r"LINK%20(SS-[0-9A-F]{12})", html_a).group(1)
    raw_a = _incoming_payload("919777700001", "wamid.la", f"LINK {code_a}")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        client.post("/webhooks/whatsapp", data=raw_a, content_type="application/json", headers={"X-Hub-Signature-256": _sign(raw_a)})
    client.post("/logout", data={"csrf_token": csrf_a})

    # User B proves ownership of same phone via new one-time code -> User A is unlinked!
    auth_helpers["register"](email="new_owner@example.com")
    csrf_b = auth_helpers["get_csrf"]("/settings")
    html_b = client.post("/settings/whatsapp/connect-link", data={"csrf_token": csrf_b}, follow_redirects=True).data.decode()
    code_b = re.search(r"LINK%20(SS-[0-9A-F]{12})", html_b).group(1)
    raw_b = _incoming_payload("919777700001", "wamid.lb", f"LINK {code_b}")
    with patch("app.services.whatsapp.requests.post", return_value=_meta_ok()):
        client.post("/webhooks/whatsapp", data=raw_b, content_type="application/json", headers={"X-Hub-Signature-256": _sign(raw_b)})

    with app.app_context():
        db = get_db()
        uid_a = db.execute("SELECT id FROM users WHERE email = 'old_owner@example.com'").fetchone()["id"]
        uid_b = db.execute("SELECT id FROM users WHERE email = 'new_owner@example.com'").fetchone()["id"]
        assert get_whatsapp_preferences(db, uid_a)["phone_number"] == ""
        assert get_whatsapp_preferences(db, uid_a)["opted_in"] is False
        assert get_whatsapp_preferences(db, uid_b)["phone_number"] == "919777700001"
        assert get_whatsapp_preferences(db, uid_b)["opted_in"] is True
