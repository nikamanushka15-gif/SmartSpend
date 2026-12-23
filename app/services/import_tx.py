"""CSV transaction import, duplicate detection, and confirmed batch saving.

Note: UPI screenshot OCR runs strictly in the user's browser via Tesseract.js.
Image files are never uploaded to or stored on the SmartSpend server.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.constants import PAYMENT_METHODS
from app.security import parse_iso_date, parse_positive_amount
from app.services.budgets import sync_budget_notifications

MAX_IMPORT_ROWS = 200
MAX_CSV_BYTES = 512 * 1024  # 512 KB

_HEADER_ALIASES = {
    "date": {
        "date",
        "tx_date",
        "tx date",
        "transaction date",
        "txn date",
        "value date",
        "posted date",
    },
    "title": {
        "title",
        "description",
        "narration",
        "merchant",
        "payee",
        "particulars",
        "details",
        "name",
        "item",
    },
    "amount": {
        "amount",
        "amt",
        "value",
        "total",
        "transaction amount",
        "txn amount",
    },
    "debit": {
        "debit",
        "debit amount",
        "withdrawal",
        "withdrawal amt",
        "withdrawal amount",
        "dr",
        "paid",
        "outflow",
    },
    "credit": {
        "credit",
        "credit amount",
        "deposit",
        "deposit amt",
        "deposit amount",
        "cr",
        "received",
        "inflow",
    },
    "type": {
        "type",
        "tx_type",
        "tx type",
        "transaction type",
        "dr/cr",
        "cr/dr",
        "direction",
    },
    "category": {
        "category",
        "category_name",
        "category name",
        "source",
        "tag",
    },
    "payment_method": {
        "payment_method",
        "payment method",
        "payment",
        "mode",
        "method",
        "channel",
    },
    "notes": {
        "notes",
        "note",
        "remarks",
        "remark",
        "ref",
        "reference",
        "utr",
    },
}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d %B %Y",
    "%d-%B-%Y",
    "%d/%m/%y",
    "%d-%m-%y",
)

_PAYMENT_ALIASES = {
    "upi": "UPI",
    "gpay": "UPI",
    "google pay": "UPI",
    "phonepe": "UPI",
    "paytm": "UPI",
    "bhim": "UPI",
    "cash": "Cash",
    "debit": "Debit Card",
    "debit card": "Debit Card",
    "card": "Debit Card",
    "credit": "Credit Card",
    "credit card": "Credit Card",
    "bank": "Bank Transfer",
    "bank transfer": "Bank Transfer",
    "neft": "Bank Transfer",
    "imps": "Bank Transfer",
    "rtgs": "Bank Transfer",
    "net banking": "Net Banking",
    "netbanking": "Net Banking",
    "wallet": "Wallet",
}


def normalize_date_input(raw: str | None) -> str | None:
    """Parse common date strings (ISO, DD/MM/YYYY, DD-MM-YYYY, DD MMM YYYY) into YYYY-MM-DD."""
    if not raw:
        return None
    text = str(raw).strip()
    # Strip trailing time portion if present (e.g., "2026-12-20 14:30:00" or "20/12/2026, 2:30 PM")
    text = re.split(r"[\sT,]+(?=\d{1,2}:\d{2})", text, maxsplit=1)[0].strip()
    text = re.sub(r"\s+", " ", text)
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_signed_amount(raw: str | None) -> Decimal | None:
    """Parse currency strings like '₹1,250.50', 'Rs. 450', '-200.00' into a Decimal."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Remove currency symbols, words, and spaces
    cleaned = re.sub(r"(?i)(?:₹|rs\.?|inr|usd|eur|gbp|\$|€|£|\s)", "", text)
    cleaned = cleaned.replace(",", "")
    # Handle trailing DR / CR notation from bank exports
    suffix_sign = 1
    if re.search(r"(?i)dr$", cleaned):
        suffix_sign = -1
        cleaned = cleaned[:-2]
    elif re.search(r"(?i)cr$", cleaned):
        cleaned = cleaned[:-2]
    # Handle accounting parentheses e.g. (450.00)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        suffix_sign = -1
        cleaned = cleaned[1:-1]
    if not cleaned:
        return None
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None
    if dec.is_nan() or dec.is_infinite():
        return None
    if dec > 0 and suffix_sign < 0:
        dec = -dec
    return round(dec, 2)


def normalize_payment_method(raw: str | None, fallback: str = "UPI") -> str:
    """Map free-text payment mode to a supported PAYMENT_METHODS value."""
    if not raw:
        return fallback
    cleaned = " ".join(str(raw).strip().lower().split())
    if cleaned in _PAYMENT_ALIASES:
        return _PAYMENT_ALIASES[cleaned]
    for method in PAYMENT_METHODS:
        if method.lower() == cleaned:
            return method
    if "upi" in cleaned:
        return "UPI"
    if "credit" in cleaned:
        return "Credit Card"
    if "debit" in cleaned:
        return "Debit Card"
    if "cash" in cleaned:
        return "Cash"
    if "net" in cleaned and "bank" in cleaned:
        return "Net Banking"
    if "wallet" in cleaned:
        return "Wallet"
    if "bank" in cleaned or "neft" in cleaned or "imps" in cleaned:
        return "Bank Transfer"
    return "Other"


def normalize_tx_key(tx_type: str, tx_date: str, amount: float | Decimal | str, title: str) -> tuple[str, str, str, str]:
    """Build a canonical duplicate-detection key (SQLite & PostgreSQL safe)."""
    norm_type = (tx_type or "").strip().lower()
    norm_date = (tx_date or "").strip()[:10]
    try:
        norm_amount = f"{round(Decimal(str(amount)), 2):.2f}"
    except (InvalidOperation, ValueError):
        norm_amount = "0.00"
    norm_title = " ".join((title or "").strip().lower().split())
    return (norm_type, norm_date, norm_amount, norm_title)


def _find_existing_keys(db, user_id: int, dates: list[str]) -> set[tuple[str, str, str, str]]:
    """Fetch existing transactions for this user within the relevant date range."""
    valid_dates = [d for d in dates if d]
    if not valid_dates:
        return set()
    min_date = min(valid_dates)
    max_date = max(valid_dates)
    rows = db.execute(
        """
        SELECT type, tx_date, amount, title
        FROM transactions
        WHERE user_id = ? AND tx_date >= ? AND tx_date <= ?
        """,
        (user_id, min_date, max_date),
    ).fetchall()
    return {
        normalize_tx_key(r["type"], r["tx_date"], r["amount"], r["title"])
        for r in rows
    }


def mark_duplicates(db, user_id: int, rows: list[dict]) -> list[dict]:
    """Annotate candidate rows with is_duplicate and duplicate_reason without mutating DB."""
    valid_dates = [str(r.get("tx_date", "")).strip() for r in rows if parse_iso_date(str(r.get("tx_date", "")))]
    existing = _find_existing_keys(db, user_id, valid_dates)
    seen_in_batch: set[tuple[str, str, str, str]] = set()

    annotated = []
    for row in rows:
        item = dict(row)
        tx_type = str(item.get("type", "")).strip().lower()
        tx_date = parse_iso_date(str(item.get("tx_date", "")).strip()) or ""
        amount = parse_positive_amount(item.get("amount"))
        title = str(item.get("title", "")).strip()

        item["is_duplicate"] = False
        item["duplicate_reason"] = ""

        if tx_type in ("income", "expense") and tx_date and amount is not None and title:
            key = normalize_tx_key(tx_type, tx_date, amount, title)
            if key in existing:
                item["is_duplicate"] = True
                item["duplicate_reason"] = "already_saved"
            elif key in seen_in_batch:
                item["is_duplicate"] = True
                item["duplicate_reason"] = "duplicate_in_batch"
            else:
                seen_in_batch.add(key)

        annotated.append(item)
    return annotated


def _match_header_map(fieldnames: list[str]) -> dict[str, str]:
    """Map canonical column keys to actual CSV header names."""
    mapping: dict[str, str] = {}
    for raw_name in fieldnames:
        if raw_name is None:
            continue
        cleaned = " ".join(str(raw_name).strip().lower().replace("_", " ").split())
        if not cleaned:
            continue
        for canonical, aliases in _HEADER_ALIASES.items():
            if canonical in mapping:
                continue
            if cleaned in aliases or cleaned.replace(" ", "_") in aliases:
                mapping[canonical] = raw_name
                break
    return mapping


def _find_category_id(categories: list[dict], kind: str, raw_name: str | None) -> tuple[int | None, str]:
    """Match a category name (case-insensitive) for the given kind, falling back to 'Other'."""
    eligible = [c for c in categories if c["kind"] == kind]
    if raw_name:
        target = " ".join(str(raw_name).strip().lower().split())
        for c in eligible:
            if c["name"].strip().lower() == target:
                return c["id"], c["name"]
    for c in eligible:
        if c["name"].strip().lower() == "other":
            return c["id"], c["name"]
    if eligible:
        return eligible[0]["id"], eligible[0]["name"]
    return None, ""


def _parse_type_hint(raw_type: str | None, signed_amount: Decimal | None) -> str:
    """Infer 'income' or 'expense' from an explicit type column or numeric sign."""
    if raw_type:
        t = str(raw_type).strip().lower()
        if t in ("income", "credit", "cr", "deposit", "in", "inflow", "received", "refund"):
            return "income"
        if t in ("expense", "debit", "dr", "withdrawal", "out", "outflow", "paid", "spent"):
            return "expense"
    if signed_amount is not None and signed_amount < 0:
        return "expense"
    return "expense"


def parse_csv_transactions(
    csv_text: str,
    categories: list[dict],
    max_rows: int = MAX_IMPORT_ROWS,
) -> tuple[list[dict], list[dict], str | None]:
    """
    Parse CSV text into preview transaction rows.

    Returns (rows, row_errors, fatal_error).
    Does NOT write anything to the database.
    """
    if not csv_text or not csv_text.strip():
        return [], [], "The uploaded CSV file is empty."

    cleaned_text = csv_text.lstrip("\ufeff")
    sample = cleaned_text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","

    reader = csv.DictReader(io.StringIO(cleaned_text), delimiter=delimiter)
    if not reader.fieldnames:
        return [], [], "Could not detect CSV column headers."

    header_map = _match_header_map(list(reader.fieldnames))
    if "date" not in header_map:
        return [], [], "CSV must include a date column (e.g. Date or tx_date)."
    if "amount" not in header_map and "debit" not in header_map and "credit" not in header_map:
        return [], [], "CSV must include an Amount column or Debit/Credit columns."

    rows: list[dict] = []
    row_errors: list[dict] = []
    non_empty_count = 0

    for idx, raw_row in enumerate(reader, start=2):  # 1 is header
        if not raw_row or not any(str(v or "").strip() for v in raw_row.values()):
            continue
        non_empty_count += 1
        if non_empty_count > max_rows:
            return [], [], f"CSV has more than {max_rows} rows. Please split it into smaller files."

        raw_date = str(raw_row.get(header_map["date"], "") or "").strip()
        tx_date = normalize_date_input(raw_date)
        if not tx_date:
            row_errors.append({"row": idx, "error": f"Invalid date '{raw_date or 'empty'}'."})
            continue

        raw_title = str(raw_row.get(header_map["title"], "") or "").strip() if "title" in header_map else ""
        if not raw_title:
            row_errors.append({"row": idx, "error": "Missing title/description."})
            continue
        title = " ".join(raw_title.split())[:120]

        tx_type = "expense"
        abs_amount: Decimal | None = None

        if "debit" in header_map or "credit" in header_map:
            dr_val = parse_signed_amount(raw_row.get(header_map["debit"], "")) if "debit" in header_map else None
            cr_val = parse_signed_amount(raw_row.get(header_map["credit"], "")) if "credit" in header_map else None
            dr_pos = abs(dr_val) if dr_val is not None and dr_val != 0 else None
            cr_pos = abs(cr_val) if cr_val is not None and cr_val != 0 else None
            if dr_pos and not cr_pos:
                tx_type = "expense"
                abs_amount = dr_pos
            elif cr_pos and not dr_pos:
                tx_type = "income"
                abs_amount = cr_pos
            elif dr_pos and cr_pos:
                row_errors.append({"row": idx, "error": "Row has both Debit and Credit values."})
                continue

        if abs_amount is None and "amount" in header_map:
            signed_amt = parse_signed_amount(raw_row.get(header_map["amount"], ""))
            if signed_amt is None or signed_amt == 0:
                row_errors.append({"row": idx, "error": "Invalid or zero amount."})
                continue
            raw_type_hint = raw_row.get(header_map["type"], "") if "type" in header_map else ""
            tx_type = _parse_type_hint(raw_type_hint, signed_amt)
            abs_amount = abs(signed_amt)

        if abs_amount is None or abs_amount <= 0 or abs_amount > Decimal("999999999.99"):
            row_errors.append({"row": idx, "error": "Missing or out-of-range amount."})
            continue

        raw_cat = raw_row.get(header_map["category"], "") if "category" in header_map else ""
        cat_id, cat_name = _find_category_id(categories, tx_type, raw_cat)

        raw_pm = raw_row.get(header_map["payment_method"], "") if "payment_method" in header_map else ""
        payment_method = normalize_payment_method(raw_pm, fallback="UPI")

        raw_notes = str(raw_row.get(header_map["notes"], "") or "").strip() if "notes" in header_map else ""
        notes = raw_notes[:500]

        rows.append(
            {
                "row": idx,
                "type": tx_type,
                "title": title,
                "amount": float(round(abs_amount, 2)),
                "tx_date": tx_date,
                "category_id": cat_id,
                "category_name": cat_name,
                "payment_method": payment_method,
                "notes": notes,
            }
        )

    return rows, row_errors, None


def save_confirmed_transactions(db, user_id: int, rows: list) -> dict:
    """Validate and insert user-confirmed transactions, skipping duplicates safely."""
    if not isinstance(rows, list) or not rows:
        return {"inserted": 0, "skipped_duplicates": 0, "budget_alerts": 0, "errors": [{"row": 0, "error": "No rows selected."}]}
    if len(rows) > MAX_IMPORT_ROWS:
        return {
            "inserted": 0,
            "skipped_duplicates": 0,
            "budget_alerts": 0,
            "errors": [{"row": 0, "error": f"Maximum {MAX_IMPORT_ROWS} rows can be imported at once."}],
        }

    # Pre-validate and collect candidate dates for duplicate check
    cat_rows = db.execute(
        """
        SELECT id, name, kind
        FROM categories
        WHERE user_id IS NULL OR user_id = ?
        """,
        (user_id,),
    ).fetchall()
    cat_map = {(c["id"], c["kind"]): c["name"] for c in cat_rows}

    candidate_dates: list[str] = []
    for raw in rows:
        if isinstance(raw, dict):
            parsed_d = parse_iso_date(str(raw.get("tx_date", "")).strip())
            if parsed_d:
                candidate_dates.append(parsed_d)

    existing_keys = _find_existing_keys(db, user_id, candidate_dates)
    seen_keys: set[tuple[str, str, str, str]] = set()

    inserted = 0
    skipped_duplicates = 0
    errors: list[dict] = []
    expense_periods: set[str] = set()

    for idx, raw in enumerate(rows, start=1):
        if not isinstance(raw, dict):
            errors.append({"row": idx, "error": "Invalid row format."})
            continue

        tx_type = str(raw.get("type", "")).strip().lower()
        if tx_type not in ("income", "expense"):
            errors.append({"row": idx, "error": "Type must be income or expense."})
            continue

        title = " ".join(str(raw.get("title", "")).strip().split())
        if not title or len(title) > 120:
            errors.append({"row": idx, "error": "Title is required (max 120 characters)."})
            continue

        amount = parse_positive_amount(raw.get("amount"))
        if amount is None:
            errors.append({"row": idx, "error": "Amount must be a valid positive number."})
            continue

        tx_date = parse_iso_date(str(raw.get("tx_date", "")).strip())
        if tx_date is None:
            errors.append({"row": idx, "error": "Date must be YYYY-MM-DD."})
            continue

        payment_method = str(raw.get("payment_method", "")).strip()
        if payment_method not in PAYMENT_METHODS:
            errors.append({"row": idx, "error": "Invalid payment method."})
            continue

        notes = str(raw.get("notes", "") or "").strip()
        if len(notes) > 500:
            errors.append({"row": idx, "error": "Notes must be 500 characters or fewer."})
            continue

        raw_cat_id = raw.get("category_id")
        try:
            cat_id = int(raw_cat_id)
        except (TypeError, ValueError):
            errors.append({"row": idx, "error": "Please select a valid category."})
            continue

        cat_name = cat_map.get((cat_id, tx_type))
        if not cat_name:
            errors.append({"row": idx, "error": "Selected category is not accessible for this type."})
            continue

        key = normalize_tx_key(tx_type, tx_date, amount, title)
        if key in existing_keys or key in seen_keys:
            skipped_duplicates += 1
            continue

        db.execute(
            """
            INSERT INTO transactions (user_id, category_id, type, title, amount, category_name, tx_date, payment_method, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, cat_id, tx_type, title, amount, cat_name, tx_date, payment_method, notes),
        )
        seen_keys.add(key)
        inserted += 1
        if tx_type == "expense":
            expense_periods.add(tx_date[:7])

    if inserted > 0:
        db.commit()

    budget_alerts = 0
    for period in sorted(expense_periods):
        budget_alerts += sync_budget_notifications(db, user_id, period)

    return {
        "inserted": inserted,
        "skipped_duplicates": skipped_duplicates,
        "budget_alerts": budget_alerts,
        "errors": errors,
    }
