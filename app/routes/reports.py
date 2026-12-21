"""Reports routes: preview, PDF download, and Excel download."""

from flask import Blueprint, g, render_template, request, send_file

from app.db import get_db
from app.security import login_required
from app.services.reports import (
    build_report_data,
    generate_excel_report,
    generate_pdf_report,
    resolve_report_period,
)

bp = Blueprint("reports", __name__)


def _get_period_from_args():
    return resolve_report_period(
        mode=request.args.get("mode", "month"),
        month_param=request.args.get("month", ""),
        raw_from=request.args.get("date_from", ""),
        raw_to=request.args.get("date_to", ""),
    )


@bp.route("/reports")
@login_required
def index():
    db = get_db()
    period = _get_period_from_args()
    data = build_report_data(db, g.user, g.user_settings["currency"], period)

    return render_template(
        "reports/index.html",
        active_nav="reports",
        page_title="Reports",
        page_subtitle="Generate real PDF and Excel financial reports",
        report=data,
        period=period,
    )


@bp.route("/reports/export/pdf")
@login_required
def export_pdf():
    db = get_db()
    period = _get_period_from_args()
    data = build_report_data(db, g.user, g.user_settings["currency"], period)
    pdf_buf = generate_pdf_report(data)
    filename = f"SmartSpend_Report_{period['file_tag']}.pdf"
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@bp.route("/reports/export/excel")
@login_required
def export_excel():
    db = get_db()
    period = _get_period_from_args()
    data = build_report_data(db, g.user, g.user_settings["currency"], period)
    xlsx_buf = generate_excel_report(data)
    filename = f"SmartSpend_Report_{period['file_tag']}.xlsx"
    return send_file(
        xlsx_buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )
