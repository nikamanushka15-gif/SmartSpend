"""Routes for root-scope PWA service worker and any static app-level files."""

import os
from flask import Blueprint, current_app, make_response, send_from_directory

bp = Blueprint("pages", __name__)


@bp.route("/sw.js", methods=["GET"])
def service_worker():
    """Serve the PWA service worker at root scope with safe no-cache headers."""
    static_dir = os.path.join(current_app.root_path, "static")
    response = make_response(
        send_from_directory(static_dir, "sw.js", mimetype="application/javascript")
    )
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Service-Worker-Allowed"] = "/"
    return response
