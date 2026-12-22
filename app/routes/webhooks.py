"""Meta WhatsApp Cloud API webhook routes (GET verification handshake & signed POST receiver)."""

import hmac
import logging

from flask import Blueprint, Response, current_app, jsonify, request

from app.db import get_db
from app.services.whatsapp import (
    handle_incoming_whatsapp_message,
    verify_webhook_signature,
)

logger = logging.getLogger(__name__)

bp = Blueprint("webhooks", __name__, url_prefix="/webhooks")


@bp.route("/whatsapp", methods=["GET"])
def whatsapp_verify():
    """Meta webhook verification handshake (hub.mode, hub.verify_token, hub.challenge)."""
    configured_token = (current_app.config.get("WHATSAPP_VERIFY_TOKEN") or "").strip()
    mode = request.args.get("hub.mode", "")
    token = request.args.get("hub.verify_token", "")
    challenge = request.args.get("hub.challenge", "")

    if not configured_token:
        logger.warning("WhatsApp webhook GET rejected: WHATSAPP_VERIFY_TOKEN is not configured.")
        return Response("Webhook verify token not configured.", status=403, mimetype="text/plain")

    if mode == "subscribe" and challenge and hmac.compare_digest(token, configured_token):
        return Response(challenge, status=200, mimetype="text/plain")

    return Response("Verification failed.", status=403, mimetype="text/plain")


@bp.route("/whatsapp", methods=["POST"])
def whatsapp_receive():
    """
    Receive incoming WhatsApp messages from Meta Cloud API.
    Strictly verifies X-Hub-Signature-256 HMAC against WHATSAPP_APP_SECRET before processing.
    """
    app_secret = (current_app.config.get("WHATSAPP_APP_SECRET") or "").strip()
    if not app_secret:
        logger.warning("WhatsApp webhook POST rejected: WHATSAPP_APP_SECRET is not configured.")
        return jsonify({"ok": False, "error": "Webhook app secret not configured."}), 403

    raw_body = request.get_data(cache=True)
    sig_header = request.headers.get("X-Hub-Signature-256")
    if not verify_webhook_signature(raw_body, sig_header, app_secret):
        logger.warning("WhatsApp webhook POST rejected: invalid X-Hub-Signature-256 header.")
        return jsonify({"ok": False, "error": "Invalid signature."}), 403

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    if payload.get("object") != "whatsapp_business_account":
        return jsonify({"status": "ignored", "results": []}), 200

    db = get_db()
    results = []

    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            for msg in value.get("messages") or []:
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") != "text":
                    continue
                sender = str(msg.get("from") or "")
                msg_id = str(msg.get("id") or "")
                text_body = str((msg.get("text") or {}).get("body") or "")
                outcome = handle_incoming_whatsapp_message(
                    db,
                    sender_phone=sender,
                    message_id=msg_id,
                    text_body=text_body,
                    config=current_app.config,
                )
                results.append(outcome)

    return jsonify({"status": "ok", "results": results}), 200
