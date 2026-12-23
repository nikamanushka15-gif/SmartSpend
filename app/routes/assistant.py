"""AI Financial Assistant routes (page + CSRF-protected, rate-limited API)."""

from flask import Blueprint, current_app, g, jsonify, render_template, request

from app.db import get_db
from app.security import login_required
from app.services.assistant import ask_assistant, build_safe_financial_context, rate_limiter

bp = Blueprint("assistant", __name__)

SUGGESTED_QUESTIONS = [
    "How much did I spend this month?",
    "What is my highest spending category?",
    "Compare my expenses with last month.",
    "How much money did I save?",
    "Where can I reduce spending?",
    "Am I following my budget?",
    "Give me a monthly financial summary.",
    "How are my savings goals doing?",
]


@bp.route("/assistant")
@login_required
def index():
    api_key_configured = bool((current_app.config.get("GEMINI_API_KEY") or "").strip()) and not bool(g.user["is_demo"])
    model_name = current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    rate_limit = int(current_app.config.get("ASSISTANT_RATE_LIMIT_PER_MIN", 10))
    max_len = int(current_app.config.get("ASSISTANT_MAX_QUESTION_LEN", 500))

    db = get_db()
    ctx = build_safe_financial_context(db, g.user["id"], g.user_settings["currency"])

    return render_template(
        "assistant/index.html",
        active_nav="assistant",
        page_title="AI Assistant",
        page_subtitle="Ask questions strictly about your own calculated financial data",
        api_key_configured=api_key_configured,
        model_name=model_name,
        rate_limit=rate_limit,
        max_question_len=max_len,
        suggested_questions=SUGGESTED_QUESTIONS,
        context=ctx,
    )


@bp.route("/api/assistant/ask", methods=["POST"])
@login_required
def ask():
    max_len = int(current_app.config.get("ASSISTANT_MAX_QUESTION_LEN", 500))
    rate_limit = int(current_app.config.get("ASSISTANT_RATE_LIMIT_PER_MIN", 10))

    payload = request.get_json(silent=True)
    raw_question = payload.get("question") if isinstance(payload, dict) else request.form.get("question", "")
    question = str(raw_question or "").strip()

    if len(question) < 2:
        return jsonify({"error": "Please enter a question (at least 2 characters)."}), 400
    if len(question) > max_len:
        return jsonify({"error": f"Question must be {max_len} characters or fewer."}), 400

    # Per-user sliding-window rate limit
    allowed, retry_after = rate_limiter.check(g.user["id"], limit=rate_limit, window_seconds=60)
    if not allowed:
        resp = jsonify(
            {
                "error": f"Rate limit reached ({rate_limit} questions per minute). Please wait {retry_after}s and try again.",
                "retry_after": retry_after,
            }
        )
        resp.status_code = 429
        resp.headers["Retry-After"] = str(retry_after)
        return resp

    is_demo = bool(g.user["is_demo"])
    result = ask_assistant(
        db=get_db(),
        user_id=g.user["id"],
        currency=g.user_settings["currency"],
        question=question,
        api_key="" if is_demo else current_app.config.get("GEMINI_API_KEY", ""),
        model=current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        timeout_ms=int(current_app.config.get("GEMINI_TIMEOUT_MS", 15000)),
    )
    if is_demo:
        result["fallback_reason"] = (
            "Demo account uses exact Python rule-based calculations; paid Gemini AI calls are disabled."
        )
    return jsonify(result)
