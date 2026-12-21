"""Tests for Phase 3B: Financial Calendar, PDF/Excel Reports, Rupee Font, Formula Injection, and Isolation."""

from datetime import date, timedelta
from io import BytesIO
from openpyxl import load_workbook

from app.services.reports import ensure_unicode_pdf_fonts, sanitize_excel_text
from reportlab.pdfbase import pdfmetrics


def _today():
    return date.today()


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


def test_calendar_month_week_day_views_and_upcoming_recurring(client, auth_helpers):
    auth_helpers["register"]()
    token = auth_helpers["get_csrf"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    bills_id = auth_helpers["get_category_id"]("Bills", "expense")

    today = _today()
    today_iso = today.isoformat()
    in_two_days = (today + timedelta(days=2)).isoformat()

    _add_tx(client, token, "income", "Cal Salary", "5000", salary_id, today_iso)
    _add_tx(client, token, "expense", "Cal Lunch", "350", food_id, today_iso)

    # Upcoming active recurring payment
    client.post(
        "/recurring/add",
        data={
            "csrf_token": token,
            "title": "Cal Fiber Bill",
            "amount": "999",
            "frequency": "monthly",
            "category_id": bills_id,
            "payment_method": "Net Banking",
            "start_date": in_two_days,
            "reminder_days_before": "3",
        },
        follow_redirects=True,
    )

    # Month view shows daily income/expense pills and upcoming recurring marker
    month_html = client.get(f"/calendar?view=month&date={today_iso}").data.decode("utf-8")
    assert "5,000.00" in month_html
    assert "350.00" in month_html
    assert "1 due" in month_html
    assert "Cal Salary" in month_html
    assert "Cal Lunch" in month_html
    assert f'data-cal-date="{today_iso}"' in month_html

    # Week view shows upcoming recurring item
    week_html = client.get(f"/calendar?view=week&date={today_iso}").data.decode("utf-8")
    assert "Cal Fiber Bill" in week_html
    assert "999.00" in week_html

    # Day view for upcoming recurring due date displays warning alert
    day_html = client.get(f"/calendar?view=day&date={in_two_days}").data.decode("utf-8")
    assert "Upcoming Recurring Payments Due" in day_html
    assert "Cal Fiber Bill" in day_html


def test_pdf_export_uses_unicode_rupee_font(client, auth_helpers):
    # Verify embedded font actually contains U+20B9 (₹)
    reg_name, bold_name = ensure_unicode_pdf_fonts()
    assert reg_name != "Helvetica", "Expected a Unicode TTF font with Rupee glyph support"
    reg_font = pdfmetrics.getFont(reg_name)
    bold_font = pdfmetrics.getFont(bold_name)
    assert 0x20B9 in reg_font.face.charToGlyph
    assert 0x20B9 in bold_font.face.charToGlyph

    auth_helpers["register"](full_name="Meera Patel", email="meera@example.com", password="Password1")
    token = auth_helpers["get_csrf"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    today = _today()
    month = today.strftime("%Y-%m")

    _add_tx(client, token, "income", "Salary Credit", "25000", salary_id, today.isoformat())
    _add_tx(client, token, "expense", "Monthly Groceries", "4200", food_id, today.isoformat())
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "Food Cap", "category_id": food_id, "period_month": month, "amount": "5000"},
    )

    # Preview page
    prev = client.get(f"/reports?mode=month&month={month}")
    assert prev.status_code == 200
    assert b"25,000.00" in prev.data
    assert b"4,200.00" in prev.data
    assert b"20,800.00" in prev.data
    assert b"Food Cap" in prev.data

    # PDF export
    pdf_res = client.get(f"/reports/export/pdf?mode=month&month={month}")
    assert pdf_res.status_code == 200
    assert pdf_res.mimetype == "application/pdf"
    assert "attachment;" in pdf_res.headers["Content-Disposition"]
    assert pdf_res.data.startswith(b"%PDF-")
    # ReportLab embeds the TrueType font using its PostScript subset name (e.g. AAAAAA+SegoeUI)
    assert any(name in pdf_res.data for name in (b"SegoeUI", b"Arial", b"Calibri", b"DejaVuSans", b"NotoSans"))
    assert len(pdf_res.data) > 10000

    # Verify the Indian Rupee code point U+20B9 actually appears in the PDF's decompressed ToUnicode CMap
    import re, zlib
    found_rupee = False
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_res.data, re.DOTALL):
        try:
            decoded = zlib.decompress(match.group(1))
        except zlib.error:
            continue
        if b"20b9" in decoded.lower():
            found_rupee = True
            break
    assert found_rupee, "Expected U+20B9 (₹) mapping inside the PDF's embedded ToUnicode CMap"


def test_excel_export_contents_and_formula_injection_prevention(client, auth_helpers):
    # Direct unit checks for sanitizer
    assert sanitize_excel_text("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_excel_text("+1+1") == "'+1+1"
    assert sanitize_excel_text("-2+3") == "'-2+3"
    assert sanitize_excel_text("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert sanitize_excel_text("\t=1+1") == "'\t=1+1"
    assert sanitize_excel_text("\r=2+2") == "'\r=2+2"
    assert sanitize_excel_text("  =SUM(1,2)") == "'  =SUM(1,2)"
    assert sanitize_excel_text("Normal Groceries") == "Normal Groceries"

    auth_helpers["register"](full_name="=EVIL_NAME", email="excel@example.com", password="Password1")
    token = auth_helpers["get_csrf"]()
    salary_id = auth_helpers["get_category_id"]("Salary", "income")
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    today = _today()
    month = today.strftime("%Y-%m")

    _add_tx(client, token, "income", "+Income Formula", "10000", salary_id, today.isoformat(), notes="@note")
    _add_tx(client, token, "expense", "=HYPERLINK(\"http://evil\")", "1500", food_id, today.isoformat(), notes="-dangerous")
    client.post(
        "/budgets/add",
        data={"csrf_token": token, "name": "@BudgetCalc", "category_id": food_id, "period_month": month, "amount": "3000"},
    )

    xlsx_res = client.get(f"/reports/export/excel?mode=month&month={month}")
    assert xlsx_res.status_code == 200
    assert xlsx_res.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert "attachment;" in xlsx_res.headers["Content-Disposition"]

    wb = load_workbook(BytesIO(xlsx_res.data), data_only=False)
    assert wb.sheetnames == ["Summary", "Transactions", "Categories", "Budgets"]

    # Check Summary KPIs and sanitized name
    ws_sum = wb["Summary"]
    assert ws_sum["B3"].value == "'=EVIL_NAME"
    summary_values = {ws_sum.cell(r, 1).value: ws_sum.cell(r, 2).value for r in range(11, 16)}
    assert summary_values["Total Income"] == 10000.0
    assert summary_values["Total Expenses"] == 1500.0
    assert summary_values["Net Savings"] == 8500.0

    # Ensure NO cell anywhere in Transactions or Budgets is an Excel formula (data_type == 'f')
    ws_tx = wb["Transactions"]
    titles = [ws_tx.cell(r, 3).value for r in range(2, ws_tx.max_row + 1)]
    notes = [ws_tx.cell(r, 7).value for r in range(2, ws_tx.max_row + 1)]
    assert "'+Income Formula" in titles
    assert "'=HYPERLINK(\"http://evil\")" in titles
    assert "'@note" in notes
    assert "'-dangerous" in notes
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"Unexpected formula cell in {ws.title}!{cell.coordinate}: {cell.value}"

    # Budget name sanitized
    assert wb["Budgets"]["B2"].value == "'@BudgetCalc"


def test_phase3b_cross_user_isolation(client, auth_helpers):
    food_id = auth_helpers["get_category_id"]("Food", "expense")
    today_iso = _today().isoformat()
    month = _today().strftime("%Y-%m")

    auth_helpers["register"](full_name="Alice", email="alice3b@example.com", password="Password1")
    token_a = auth_helpers["get_csrf"]()
    _add_tx(client, token_a, "expense", "Alice Secret Dinner", "4321", food_id, today_iso)
    auth_helpers["logout"]()

    auth_helpers["register"](full_name="Bob", email="bob3b@example.com", password="Password1")

    # Calendar must not leak Alice's transaction
    assert b"Alice Secret Dinner" not in client.get(f"/calendar?view=day&date={today_iso}").data

    # Reports preview & Excel export must not leak Alice's transaction
    assert b"Alice Secret Dinner" not in client.get(f"/reports?mode=month&month={month}").data
    wb = load_workbook(BytesIO(client.get(f"/reports/export/excel?mode=month&month={month}").data))
    tx_sheet = wb["Transactions"]
    assert tx_sheet.max_row == 1  # Header row only!
