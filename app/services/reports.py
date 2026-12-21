"""PDF (ReportLab) and Excel (OpenPyXL) report generation from real user records."""

import calendar as pycal
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import sqlite3

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.constants import CURRENCY_SYMBOLS, DEFAULT_CURRENCY
from app.security import parse_iso_date
from app.services.budgets import get_budgets_with_progress, validate_period_month

# Characters that spreadsheet applications can interpret as formula prefixes
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_PDF_FONTS_INITIALIZED = False
_PDF_FONT_REGULAR = "Helvetica"
_PDF_FONT_BOLD = "Helvetica-Bold"


def sanitize_excel_text(value) -> str:
    """
    Prevent spreadsheet formula injection (CSV/Excel Injection) by prefixing
    any user-supplied string starting with =, +, -, @, tab, or CR with a single quote.
    """
    if value is None:
        return ""
    text = str(value)
    if text and (text.startswith(_FORMULA_PREFIXES) or text.lstrip().startswith(_FORMULA_PREFIXES)):
        return "'" + text
    return text


def _font_supports_rupee(ttfont: TTFont) -> bool:
    """Return True if the TTF font includes the Indian Rupee sign U+20B9."""
    try:
        cmap = ttfont.face.charToGlyph
        return 0x20B9 in cmap
    except Exception:
        return False


def ensure_unicode_pdf_fonts() -> tuple[str, str]:
    """
    Register a Unicode TTF font pair supporting the Rupee symbol (₹ / U+20B9).
    Caches registration safely across requests.
    """
    global _PDF_FONTS_INITIALIZED, _PDF_FONT_REGULAR, _PDF_FONT_BOLD
    if _PDF_FONTS_INITIALIZED:
        return _PDF_FONT_REGULAR, _PDF_FONT_BOLD

    candidates = [
        ("SmartSpendSans", r"C:\Windows\Fonts\segoeui.ttf", "SmartSpendSans-Bold", r"C:\Windows\Fonts\segoeuib.ttf"),
        ("SmartSpendSans", r"C:\Windows\Fonts\arial.ttf", "SmartSpendSans-Bold", r"C:\Windows\Fonts\arialbd.ttf"),
        ("SmartSpendSans", r"C:\Windows\Fonts\calibri.ttf", "SmartSpendSans-Bold", r"C:\Windows\Fonts\calibrib.ttf"),
        ("SmartSpendSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "SmartSpendSans-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("SmartSpendSans", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "SmartSpendSans-Bold", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
    ]

    for reg_name, reg_path, bold_name, bold_path in candidates:
        if not Path(reg_path).is_file():
            continue
        try:
            reg_font = TTFont(reg_name, reg_path)
            if not _font_supports_rupee(reg_font):
                continue
            pdfmetrics.registerFont(reg_font)
            if Path(bold_path).is_file():
                bold_font = TTFont(bold_name, bold_path)
                if _font_supports_rupee(bold_font):
                    pdfmetrics.registerFont(bold_font)
                    _PDF_FONT_BOLD = bold_name
                else:
                    _PDF_FONT_BOLD = reg_name
            else:
                _PDF_FONT_BOLD = reg_name
            _PDF_FONT_REGULAR = reg_name
            break
        except Exception:
            continue

    _PDF_FONTS_INITIALIZED = True
    return _PDF_FONT_REGULAR, _PDF_FONT_BOLD


def _to_dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _to_money(value) -> float:
    return float(round(_to_dec(value), 2))


def _fmt_money(value: float, symbol: str) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}{symbol}{abs(value):,.2f}"


def resolve_report_period(
    mode: str = "month",
    month_param: str = "",
    raw_from: str = "",
    raw_to: str = "",
) -> dict:
    """Resolve and validate either a monthly or custom date-range report period."""
    today = date.today()
    mode = (mode or "month").strip().lower()

    if mode == "custom":
        d_from = parse_iso_date(raw_from) or today.replace(day=1).isoformat()
        d_to = parse_iso_date(raw_to) or today.isoformat()
        if d_from > d_to:
            d_from, d_to = d_to, d_from
        label = f"{d_from} to {d_to}"
        file_tag = f"{d_from}_to_{d_to}"
        month_val = d_from[:7]
    else:
        mode = "month"
        month_val = validate_period_month(month_param) or today.strftime("%Y-%m")
        dt = datetime.strptime(month_val, "%Y-%m").date()
        last_day = pycal.monthrange(dt.year, dt.month)[1]
        d_from = dt.replace(day=1).isoformat()
        d_to = dt.replace(day=last_day).isoformat()
        label = dt.strftime("%B %Y")
        file_tag = month_val

    return {
        "mode": mode,
        "month": month_val,
        "date_from": d_from,
        "date_to": d_to,
        "label": label,
        "file_tag": file_tag,
    }


def _months_in_range(date_from: str, date_to: str) -> list[str]:
    start = datetime.strptime(date_from[:7], "%Y-%m").date()
    end = datetime.strptime(date_to[:7], "%Y-%m").date()
    months = []
    cur_y, cur_m = start.year, start.month
    while (cur_y, cur_m) <= (end.year, end.month) and len(months) < 24:
        months.append(f"{cur_y:04d}-{cur_m:02d}")
        cur_m += 1
        if cur_m == 13:
            cur_m = 1
            cur_y += 1
    return months


def build_report_data(
    db: sqlite3.Connection,
    user: sqlite3.Row,
    currency: str,
    period: dict,
) -> dict:
    """Gather all real database records strictly scoped to user['id'] for a report period."""
    user_id = int(user["id"])
    symbol = CURRENCY_SYMBOLS.get(currency, CURRENCY_SYMBOLS[DEFAULT_CURRENCY])
    d_from = period["date_from"]
    d_to = period["date_to"]

    transactions = [
        dict(r)
        for r in db.execute(
            """
            SELECT id, type, title, amount, category_name, tx_date, payment_method, notes
            FROM transactions
            WHERE user_id = ? AND tx_date >= ? AND tx_date <= ?
            ORDER BY tx_date ASC, id ASC
            """,
            (user_id, d_from, d_to),
        ).fetchall()
    ]

    total_inc = sum((_to_dec(t["amount"]) for t in transactions if t["type"] == "income"), Decimal("0"))
    total_exp = sum((_to_dec(t["amount"]) for t in transactions if t["type"] == "expense"), Decimal("0"))
    net_savings = total_inc - total_exp
    savings_rate = float(round((net_savings / total_inc) * Decimal("100"), 1)) if total_inc > 0 else None

    # Category-wise expense breakdown
    cat_totals: dict[str, Decimal] = {}
    cat_counts: dict[str, int] = {}
    for t in transactions:
        if t["type"] == "expense":
            name = t["category_name"]
            cat_totals[name] = cat_totals.get(name, Decimal("0")) + _to_dec(t["amount"])
            cat_counts[name] = cat_counts.get(name, 0) + 1

    categories = []
    for name, amt_dec in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True):
        pct = float(round((amt_dec / total_exp) * Decimal("100"), 1)) if total_exp > 0 else 0.0
        categories.append(
            {
                "name": name,
                "total": _to_money(amt_dec),
                "percentage": pct,
                "count": cat_counts[name],
            }
        )

    # Budgets overlapping the months in this reporting period
    budgets = []
    for ym in _months_in_range(d_from, d_to):
        budgets.extend(get_budgets_with_progress(db, user_id, ym))

    return {
        "user": {"full_name": user["full_name"], "email": user["email"]},
        "currency": currency,
        "symbol": symbol,
        "period": period,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "summary": {
            "total_income": _to_money(total_inc),
            "total_expenses": _to_money(total_exp),
            "net_savings": _to_money(net_savings),
            "savings_rate": savings_rate,
            "tx_count": len(transactions),
        },
        "categories": categories,
        "budgets": budgets,
        "transactions": transactions,
    }


def _xml_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def generate_pdf_report(data: dict) -> BytesIO:
    """Render a crisp Unicode PDF financial report containing proper ₹ glyphs."""
    reg_font, bold_font = ensure_unicode_pdf_fonts()
    symbol = data["symbol"]
    summary = data["summary"]
    buf = BytesIO()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"SmartSpend Report — {data['period']['label']}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "SS_Title", parent=styles["Title"], fontName=bold_font, fontSize=20,
        textColor=colors.HexColor("#0f172a"), spaceAfter=2, alignment=0,
    )
    subtitle_style = ParagraphStyle(
        "SS_Sub", parent=styles["Normal"], fontName=reg_font, fontSize=9.5,
        textColor=colors.HexColor("#475569"), spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "SS_Sec", parent=styles["Heading2"], fontName=bold_font, fontSize=12,
        textColor=colors.HexColor("#1d4ed8"), spaceBefore=12, spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "SS_Body", parent=styles["Normal"], fontName=reg_font, fontSize=8.5,
        textColor=colors.HexColor("#1e293b"), leading=11,
    )

    story = [
        Paragraph("SmartSpend Financial Report", title_style),
        Paragraph("Spend smart. Save better.", subtitle_style),
    ]

    # Meta info table
    meta_rows = [
        ["Account Holder:", _xml_escape(data["user"]["full_name"]), "Reporting Period:", _xml_escape(data["period"]["label"])],
        ["Email:", _xml_escape(data["user"]["email"]), "Date Range:", f"{data['period']['date_from']} to {data['period']['date_to']}"],
        ["Currency:", f"{data['currency']} ({symbol})", "Generated:", data["generated_at"]],
    ]
    meta_table = Table(meta_rows, colWidths=[30 * mm, 60 * mm, 32 * mm, 56 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), reg_font),
                ("FONTNAME", (0, 0), (0, -1), bold_font),
                ("FONTNAME", (2, 0), (2, -1), bold_font),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#1e293b")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f9")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(meta_table)

    # Financial Summary KPIs
    story.append(Paragraph("Summary", section_style))
    rate_text = f"{summary['savings_rate']}%" if summary["savings_rate"] is not None else "N/A"
    sum_rows = [
        ["Total Income", "Total Expenses", "Net Savings", "Savings Rate", "Transactions"],
        [
            _fmt_money(summary["total_income"], symbol),
            _fmt_money(summary["total_expenses"], symbol),
            _fmt_money(summary["net_savings"], symbol),
            rate_text,
            str(summary["tx_count"]),
        ],
    ]
    sum_table = Table(sum_rows, colWidths=[38 * mm, 38 * mm, 38 * mm, 34 * mm, 30 * mm])
    sum_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), bold_font),
                ("FONTNAME", (0, 1), (-1, 1), bold_font),
                ("FONTSIZE", (0, 0), (-1, 0), 8.5),
                ("FONTSIZE", (0, 1), (-1, 1), 10.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("TEXTCOLOR", (0, 1), (0, 1), colors.HexColor("#047857")),
                ("TEXTCOLOR", (1, 1), (1, 1), colors.HexColor("#b91c1c")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                ("PADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(sum_table)

    # Category Breakdown
    story.append(Paragraph("Category-wise Expense Breakdown", section_style))
    if data["categories"]:
        cat_rows = [["Category", "Transactions", "Share", f"Amount ({symbol})"]]
        for c in data["categories"]:
            cat_rows.append([c["name"], str(c["count"]), f"{c['percentage']}%", _fmt_money(c["total"], symbol)])
        cat_table = Table(cat_rows, colWidths=[80 * mm, 30 * mm, 28 * mm, 40 * mm], repeatRows=1)
        cat_table.setStyle(_standard_table_style(reg_font, bold_font, right_cols=[1, 2, 3]))
        story.append(cat_table)
    else:
        story.append(Paragraph("No expenses recorded in this reporting period.", body_style))

    # Budget Summary
    story.append(Paragraph("Budget Summary", section_style))
    if data["budgets"]:
        bud_rows = [["Month", "Budget", "Scope", "Limit", "Spent", "Remaining", "Used", "Status"]]
        for b in data["budgets"]:
            status_label = "Exceeded" if b["status"] == "exceeded" else ("80%+ Warning" if b["status"] == "warning" else "On Track")
            bud_rows.append(
                [
                    b["period_month"],
                    b["name"][:22],
                    "Overall" if b["is_overall"] else b["category_name"][:14],
                    _fmt_money(b["budget_amount"], symbol),
                    _fmt_money(b["spent"], symbol),
                    _fmt_money(b["remaining"], symbol),
                    f"{b['percentage']}%",
                    status_label,
                ]
            )
        bud_table = Table(bud_rows, colWidths=[18 * mm, 34 * mm, 22 * mm, 23 * mm, 23 * mm, 23 * mm, 15 * mm, 20 * mm], repeatRows=1)
        bud_table.setStyle(_standard_table_style(reg_font, bold_font, right_cols=[3, 4, 5, 6], font_size=7.3))
        story.append(bud_table)
    else:
        story.append(Paragraph("No budgets configured for months inside this reporting period.", body_style))

    # Transaction History
    story.append(Paragraph("Transaction History", section_style))
    if data["transactions"]:
        tx_rows = [["Date", "Type", "Title", "Category", "Method", "Amount"]]
        for t in data["transactions"]:
            sign = "+" if t["type"] == "income" else "-"
            tx_rows.append(
                [
                    t["tx_date"],
                    t["type"].capitalize(),
                    Paragraph(_xml_escape(t["title"]), body_style),
                    Paragraph(_xml_escape(t["category_name"]), body_style),
                    t["payment_method"],
                    f"{sign}{_fmt_money(float(t['amount']), symbol)}",
                ]
            )
        tx_table = Table(tx_rows, colWidths=[22 * mm, 18 * mm, 52 * mm, 32 * mm, 24 * mm, 30 * mm], repeatRows=1)
        tx_table.setStyle(_standard_table_style(reg_font, bold_font, right_cols=[5], font_size=7.8))
        story.append(tx_table)
    else:
        story.append(Paragraph("No transactions recorded in this reporting period.", body_style))

    story.append(Spacer(1, 10))
    story.append(Paragraph(f"Font embedded for Unicode currency rendering: {reg_font}", ParagraphStyle("SS_Foot", parent=body_style, fontSize=7, textColor=colors.HexColor("#94a3b8"))))

    doc.build(story)
    buf.seek(0)
    return buf


def _standard_table_style(reg_font: str, bold_font: str, right_cols: list[int] | None = None, font_size: float = 8.2) -> TableStyle:
    cmds = [
        ("FONTNAME", (0, 0), (-1, 0), bold_font),
        ("FONTNAME", (0, 1), (-1, -1), reg_font),
        ("FONTSIZE", (0, 0), (-1, -1), font_size),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]
    for idx in right_cols or []:
        cmds.append(("ALIGN", (idx, 0), (idx, -1), "RIGHT"))
    return TableStyle(cmds)


def _auto_fit_columns(ws, max_width: int = 44) -> None:
    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        width = 12
        for cell in ws[col_letter]:
            if cell.value is not None:
                width = max(width, min(max_width, len(str(cell.value)) + 3))
        ws.column_dimensions[col_letter].width = width


def _style_excel_header(ws, row_idx: int = 1) -> None:
    fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    font = Font(bold=True, color="FFFFFF")
    for cell in ws[row_idx]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(vertical="center")


def generate_excel_report(data: dict) -> BytesIO:
    """
    Generate a styled multi-sheet Excel workbook (.xlsx) from real user records.
    All user-supplied text fields are sanitized against formula injection.
    """
    wb = Workbook()
    symbol = data["symbol"]
    summary = data["summary"]
    money_fmt = f'"{symbol}"#,##0.00'

    # Sheet 1: Summary
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append(["SmartSpend Financial Report", "Spend smart. Save better."])
    ws_sum.cell(row=1, column=1).font = Font(bold=True, size=14, color="1D4ED8")
    ws_sum.append([])
    ws_sum.append(["Account Holder", sanitize_excel_text(data["user"]["full_name"])])
    ws_sum.append(["Email", sanitize_excel_text(data["user"]["email"])])
    ws_sum.append(["Reporting Period", sanitize_excel_text(data["period"]["label"])])
    ws_sum.append(["Date Range", f"{data['period']['date_from']} to {data['period']['date_to']}"])
    ws_sum.append(["Currency", f"{data['currency']} ({symbol})"])
    ws_sum.append(["Generated At", data["generated_at"]])
    ws_sum.append([])
    ws_sum.append(["Metric", "Value"])
    _style_excel_header(ws_sum, row_idx=10)

    kpis = [
        ("Total Income", summary["total_income"], money_fmt),
        ("Total Expenses", summary["total_expenses"], money_fmt),
        ("Net Savings", summary["net_savings"], money_fmt),
        ("Savings Rate (%)", summary["savings_rate"] if summary["savings_rate"] is not None else "N/A", "0.0" if summary["savings_rate"] is not None else "@"),
        ("Transaction Count", summary["tx_count"], "0"),
    ]
    for label, val, num_fmt in kpis:
        ws_sum.append([label, val])
        cell = ws_sum.cell(row=ws_sum.max_row, column=2)
        cell.number_format = num_fmt
    _auto_fit_columns(ws_sum)

    # Sheet 2: Transactions
    ws_tx = wb.create_sheet("Transactions")
    ws_tx.append(["Date", "Type", "Title", "Category / Source", "Payment Method", f"Amount ({symbol})", "Notes"])
    _style_excel_header(ws_tx, row_idx=1)
    for t in data["transactions"]:
        r = ws_tx.max_row + 1
        ws_tx.cell(row=r, column=1, value=sanitize_excel_text(t["tx_date"]))
        ws_tx.cell(row=r, column=2, value=sanitize_excel_text(t["type"].capitalize()))
        ws_tx.cell(row=r, column=3, value=sanitize_excel_text(t["title"]))
        ws_tx.cell(row=r, column=4, value=sanitize_excel_text(t["category_name"]))
        ws_tx.cell(row=r, column=5, value=sanitize_excel_text(t["payment_method"]))
        amt_cell = ws_tx.cell(row=r, column=6, value=float(t["amount"]))
        amt_cell.number_format = money_fmt
        ws_tx.cell(row=r, column=7, value=sanitize_excel_text(t["notes"]))
    _auto_fit_columns(ws_tx)

    # Sheet 3: Categories
    ws_cat = wb.create_sheet("Categories")
    ws_cat.append(["Category", "Transaction Count", "Share (%)", f"Expense Total ({symbol})"])
    _style_excel_header(ws_cat, row_idx=1)
    for c in data["categories"]:
        r = ws_cat.max_row + 1
        ws_cat.cell(row=r, column=1, value=sanitize_excel_text(c["name"]))
        ws_cat.cell(row=r, column=2, value=int(c["count"]))
        pct_cell = ws_cat.cell(row=r, column=3, value=float(c["percentage"]))
        pct_cell.number_format = "0.0"
        tot_cell = ws_cat.cell(row=r, column=4, value=float(c["total"]))
        tot_cell.number_format = money_fmt
    _auto_fit_columns(ws_cat)

    # Sheet 4: Budgets
    ws_bud = wb.create_sheet("Budgets")
    ws_bud.append(["Month", "Budget Name", "Scope", f"Limit ({symbol})", f"Spent ({symbol})", f"Remaining ({symbol})", "Used (%)", "Status"])
    _style_excel_header(ws_bud, row_idx=1)
    for b in data["budgets"]:
        r = ws_bud.max_row + 1
        ws_bud.cell(row=r, column=1, value=sanitize_excel_text(b["period_month"]))
        ws_bud.cell(row=r, column=2, value=sanitize_excel_text(b["name"]))
        ws_bud.cell(row=r, column=3, value=sanitize_excel_text("Overall Monthly" if b["is_overall"] else b["category_name"]))
        for idx, val in ((4, b["budget_amount"]), (5, b["spent"]), (6, b["remaining"])):
            c_cell = ws_bud.cell(row=r, column=idx, value=float(val))
            c_cell.number_format = money_fmt
        p_cell = ws_bud.cell(row=r, column=7, value=float(b["percentage"]))
        p_cell.number_format = "0.0"
        status_label = "Exceeded" if b["status"] == "exceeded" else ("80%+ Warning" if b["status"] == "warning" else "On Track")
        ws_bud.cell(row=r, column=8, value=status_label)
    _auto_fit_columns(ws_bud)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
