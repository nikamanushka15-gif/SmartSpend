"""Tests for CSV import, client-side UPI screenshot scan page, and duplicate skipping."""

import io
import json

from app.db import get_db


def test_import_page_loads_and_never_uploads_images_to_server(client, auth_helpers):
    # Unauthenticated redirects to login
    resp = client.get("/transactions/import")
    assert resp.status_code == 302

    auth_helpers["register"](full_name="Import User", email="import@example.com")
    resp = client.get("/transactions/import")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "UPI Screenshot Scan" in html
    assert "CSV Import" in html
    assert "never uploaded or stored" in html
    assert "import_scan.js" in html

    # Check static JS loads Tesseract.js in-browser and never posts image files
    js_resp = client.get("/static/js/import_scan.js")
    assert js_resp.status_code == 200
    js = js_resp.get_data(as_text=True)
    assert "cdn.jsdelivr.net/npm/tesseract.js" in js
    assert "Tesseract.recognize" in js
    assert "URL.revokeObjectURL" in js
    # Only CSV parse endpoint receives multipart FormData
    assert js.count("new FormData()") == 1
    assert "parseCsvUrl" in js

    # Confirm Import / Scan button is linked from transactions/income/expenses pages
    for path in ("/transactions", "/income", "/expenses"):
        page_html = client.get(path).get_data(as_text=True)
        assert "/transactions/import" in page_html


def test_csv_parse_preview_does_not_save_and_handles_formats(client, app, auth_helpers):
    auth_helpers["register"](full_name="Import User", email="import@example.com")
    csrf = auth_helpers["get_csrf"]("/transactions/import")

    csv_content = "\ufeffDate,Description,Amount,Type,Category,Payment Method,Notes\n"
    csv_content += '20/12/2026,Zomato Dinner,"₹450.50",expense,Food,GPay,Order #12\n'
    csv_content += "2026-12-21,Freelance Logo,5000,income,Freelancing,Bank Transfer,Client A\n"
    csv_content += "bad-date,Broken Row,100,expense,Food,Cash,Should report error\n"
    csv_content += "2026-12-22,Zero Row,0,expense,Food,Cash,Zero amount\n"

    resp = client.post(
        "/api/transactions/import/parse-csv",
        data={"file": (io.BytesIO(csv_content.encode("utf-8")), "statement.csv")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert len(payload["rows"]) == 2
    assert len(payload["row_errors"]) == 2

    first = payload["rows"][0]
    assert first["tx_date"] == "2026-12-20"
    assert first["title"] == "Zomato Dinner"
    assert first["amount"] == 450.5
    assert first["type"] == "expense"
    assert first["payment_method"] == "UPI"
    assert first["category_name"] == "Food"

    second = payload["rows"][1]
    assert second["tx_date"] == "2026-12-21"
    assert second["type"] == "income"
    assert second["amount"] == 5000.0
    assert second["category_name"] == "Freelancing"

    # Parsing alone must NOT save anything to the database
    with app.app_context():
        count = get_db().execute("SELECT COUNT(*) AS c FROM transactions").fetchone()["c"]
        assert count == 0


def test_csv_parse_supports_debit_credit_columns_and_rejects_bad_files(client, auth_helpers):
    auth_helpers["register"](full_name="Import User", email="import@example.com")
    csrf = auth_helpers["get_csrf"]("/transactions/import")

    bank_csv = "Txn Date,Narration,Debit,Credit,Mode\n"
    bank_csv += "2026-12-01,Metro Recharge,250.00,,UPI\n"
    bank_csv += "02-12-2026,Pocket Money Credit,,1500.00,NEFT\n"
    bank_csv += "03-12-2026,Both Filled,100,100,Cash\n"

    resp = client.post(
        "/api/transactions/import/parse-csv",
        data={"file": (io.BytesIO(bank_csv.encode("utf-8")), "bank.csv")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["rows"]) == 2
    assert data["rows"][0]["type"] == "expense"
    assert data["rows"][0]["amount"] == 250.0
    assert data["rows"][1]["type"] == "income"
    assert data["rows"][1]["amount"] == 1500.0
    assert data["rows"][1]["payment_method"] == "Bank Transfer"
    assert len(data["row_errors"]) == 1

    # Reject non-CSV extension
    bad_ext = client.post(
        "/api/transactions/import/parse-csv",
        data={"file": (io.BytesIO(b"hello"), "notes.txt")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 400

    # Reject missing required headers
    bad_hdr = client.post(
        "/api/transactions/import/parse-csv",
        data={"file": (io.BytesIO(b"foo,bar\n1,2\n"), "bad.csv")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert bad_hdr.status_code == 400

    # Reject empty file
    empty_resp = client.post(
        "/api/transactions/import/parse-csv",
        data={"file": (io.BytesIO(b""), "empty.csv")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert empty_resp.status_code == 400


def test_confirm_saves_edited_rows_skips_duplicates_and_triggers_budget_alert(client, auth_helpers):
    auth_helpers["register"](full_name="Import User", email="import@example.com")
    csrf = auth_helpers["get_csrf"]("/transactions/import")
    food_id = auth_helpers["get_category_id"]("Food", "expense")

    # Add a Food budget of 500 for 2026-12 so confirmed import triggers alert
    b_resp = client.post(
        "/budgets/add",
        data={
            "csrf_token": csrf,
            "category_id": food_id,
            "period_month": "2026-12",
            "amount": "500",
        },
        follow_redirects=True,
    )
    assert b_resp.status_code == 200

    # Confirm two unique-looking rows where the second is an intra-batch duplicate
    rows = [
        {
            "type": "expense",
            "title": "College Canteen",
            "amount": 420,
            "tx_date": "2026-12-10",
            "category_id": food_id,
            "payment_method": "UPI",
            "notes": "Edited before save",
        },
        {
            "type": "expense",
            "title": "college   canteen",
            "amount": "420.00",
            "tx_date": "2026-12-10",
            "category_id": food_id,
            "payment_method": "UPI",
            "notes": "Duplicate in same batch",
        },
    ]

    resp = client.post(
        "/api/transactions/import/confirm",
        data=json.dumps({"rows": rows}),
        headers={"X-CSRF-Token": csrf},
        content_type="application/json",
    )
    assert resp.status_code == 200
    res = resp.get_json()
    assert res["inserted"] == 1
    assert res["skipped_duplicates"] == 1
    assert res["budget_alerts"] == 1  # 420/500 = 84% >= 80%

    # Re-submitting the same row must be skipped as an existing DB duplicate
    resp2 = client.post(
        "/api/transactions/import/confirm",
        data=json.dumps({"rows": [rows[0]]}),
        headers={"X-CSRF-Token": csrf},
        content_type="application/json",
    )
    assert resp2.status_code == 200
    res2 = resp2.get_json()
    assert res2["inserted"] == 0
    assert res2["skipped_duplicates"] == 1

    # check-duplicates flags it too
    chk = client.post(
        "/api/transactions/import/check-duplicates",
        data=json.dumps({"rows": [rows[0]]}),
        headers={"X-CSRF-Token": csrf},
        content_type="application/json",
    )
    assert chk.status_code == 200
    chk_data = chk.get_json()
    assert chk_data["duplicate_count"] == 1
    assert chk_data["rows"][0]["is_duplicate"] is True
    assert chk_data["rows"][0]["duplicate_reason"] == "already_saved"


def test_import_cross_user_isolation_and_custom_category_ownership(client, app, auth_helpers):
    # User A creates a custom category and saves a transaction
    auth_helpers["register"](full_name="Alice", email="alice@example.com")
    alice_csrf = auth_helpers["get_csrf"]("/expenses")
    client.post(
        "/categories/add",
        data={
            "csrf_token": alice_csrf,
            "name": "AliceSnacks",
            "kind": "expense",
            "color": "#38bdf8",
        },
        follow_redirects=True,
    )
    with app.app_context():
        db = get_db()
        alice_cat = db.execute("SELECT id FROM categories WHERE name = 'AliceSnacks'").fetchone()["id"]

    client.post(
        "/api/transactions/import/confirm",
        data=json.dumps(
            {
                "rows": [
                    {
                        "type": "expense",
                        "title": "Shared Coffee",
                        "amount": 120,
                        "tx_date": "2026-12-15",
                        "category_id": alice_cat,
                        "payment_method": "UPI",
                    }
                ]
            }
        ),
        headers={"X-CSRF-Token": alice_csrf},
        content_type="application/json",
    )
    auth_helpers["logout"]()

    # User B logs in: Alice's row must NOT flag as duplicate for Bob,
    # and Bob must NOT be allowed to save under Alice's custom category.
    auth_helpers["register"](full_name="Bob", email="bob@example.com")
    bob_csrf = auth_helpers["get_csrf"]("/transactions/import")
    food_id = auth_helpers["get_category_id"]("Food", "expense")

    chk = client.post(
        "/api/transactions/import/check-duplicates",
        data=json.dumps(
            {
                "rows": [
                    {
                        "type": "expense",
                        "title": "Shared Coffee",
                        "amount": 120,
                        "tx_date": "2026-12-15",
                    }
                ]
            }
        ),
        headers={"X-CSRF-Token": bob_csrf},
        content_type="application/json",
    )
    assert chk.status_code == 200
    assert chk.get_json()["duplicate_count"] == 0

    bad_cat_resp = client.post(
        "/api/transactions/import/confirm",
        data=json.dumps(
            {
                "rows": [
                    {
                        "type": "expense",
                        "title": "Hijack Attempt",
                        "amount": 50,
                        "tx_date": "2026-12-15",
                        "category_id": alice_cat,
                        "payment_method": "UPI",
                    },
                    {
                        "type": "expense",
                        "title": "Shared Coffee",
                        "amount": 120,
                        "tx_date": "2026-12-15",
                        "category_id": food_id,
                        "payment_method": "UPI",
                    },
                ]
            }
        ),
        headers={"X-CSRF-Token": bob_csrf},
        content_type="application/json",
    )
    assert bad_cat_resp.status_code == 200
    data = bad_cat_resp.get_json()
    assert data["inserted"] == 1
    assert len(data["errors"]) == 1
    assert "category" in data["errors"][0]["error"].lower()


def test_import_csrf_required_when_enabled(client, auth_helpers):
    auth_helpers["register"](full_name="CSRF User", email="csrf@example.com")

    # Without CSRF token, POST endpoints must return 403
    for path in (
        "/api/transactions/import/parse-csv",
        "/api/transactions/import/check-duplicates",
        "/api/transactions/import/confirm",
    ):
        resp = client.post(path, json={"rows": []})
        assert resp.status_code == 403
