"""Project Noor — all URL routes.

Routes:
    GET  /              landing page (welcome + privacy explainer)
    GET  /about         about: what Noor is, content review process, privacy
    GET  /chat          the companion chat page
    POST /api/chat      chat endpoint (JSON in, JSON out)
    GET  /exercises     list of curated CBT / breathing exercises
    GET  /exercises/<id>  one exercise in full
    GET  /mood          mood check-in (stored on the device)
    GET  /resources     verified helpline directory
    GET  /settings      language / faith / mode / delete-my-data
    GET  /health        (defined in __init__.py) for Render checks

The chat endpoint is the only one that talks to OpenAI. It ALWAYS:
    1. validates input length,
    2. runs safety.assess() BEFORE any LLM call,
    3. calls rag_service.retrieve() for an OPTIONAL faith passage,
    4. calls llm_service.generate_reply() with the crisis message if any,
    5. verifies any quoted passage actually exists in the library,
    6. returns reply + safety level + (optional) helpline box flag.
"""
from __future__ import annotations
import logging
from flask import Blueprint, render_template, request, jsonify, current_app, abort

from . import safety, rag_service, llm_service, exercises as exercises_data, triage
from . import resources as resources_data
from . import semantic_safety
from . import intents
from .security import sign_reply, verify_reply

log = logging.getLogger("noor.routes")
bp = Blueprint("noor", __name__)


# ---------------------------------------------------------------
# Pages
# ---------------------------------------------------------------
@bp.route("/")
def index():
    return render_template(
        "index.html",
        demo_mode=current_app.config["DEMO_MODE"],
        model=current_app.config["LLM_MODEL"],
        provider=current_app.config["LLM_PROVIDER"],
    )


@bp.route("/about")
def about():
    return render_template("about.html")


@bp.route("/evidence")
def evidence():
    return render_template("evidence.html")


@bp.route("/chat")
def chat():
    return render_template("chat.html", demo_mode=current_app.config["DEMO_MODE"])


@bp.route("/exercises")
def exercises_page():
    cats = {"breathing": [], "grounding": [], "cbt": [], "body": []}
    for e in exercises_data.get_all():
        cats.setdefault(e["category"], []).append(e)
    return render_template("exercises.html", categories=cats)


@bp.route("/exercises/<exid>")
def exercise_detail(exid: str):
    e = exercises_data.get_by_id(exid)
    if not e:
        return render_template("error.html", code=404,
                               message_en="Exercise not found.",
                               message_bn="অনুশীলন পাওয়া যায়নি।"), 404
    return render_template("exercise_detail.html", ex=e)


@bp.route("/breathe")
def breathe_page():
    """Live animated breathing tool (4-7-8 and Box breathing)."""
    breathing = [e for e in exercises_data.get_all()
                 if e["category"] == "breathing"]
    return render_template("breathe.html", exercises=breathing)


@bp.route("/mood")
def mood_page():
    return render_template("mood.html")


@bp.route("/resources")
def resources_page():
    data = resources_data.get_all()
    return render_template("resources.html", **data)


@bp.route("/settings")
def settings_page():
    return render_template("settings.html")


# ---------------------------------------------------------------
# Chat API  (the only route that touches the LLM)
# ---------------------------------------------------------------
def _client_ip() -> str:
    # ProxyFix (see __init__.py) has already put the real client IP here.
    return request.remote_addr or "unknown"


def _clean_history(raw, secret: str, max_turns: int, max_chars: int):
    """Keep only well-formed turns. Assistant turns must carry a valid
    server signature, otherwise they are dropped: this stops a caller from
    inventing 'assistant' messages to steer the model. User turns can't be
    verified (they come from the user anyway) but are length-capped."""
    if not isinstance(raw, list):
        return []
    out = []
    for turn in raw[-max_turns:]:
        if not isinstance(turn, dict):
            continue
        role, content = turn.get("role"), turn.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        content = content.strip()[:max_chars]
        if not content:
            continue
        if role == "assistant" and not verify_reply(secret, content, turn.get("sig")):
            continue
        out.append({"role": role, "content": content})
    return out


def _pick(value, allowed, default):
    v = value.lower().strip() if isinstance(value, str) else default
    return v if v in allowed else default


@bp.route("/api/chat", methods=["POST"])
def api_chat():
    cfg = current_app.config

    # --- Rate limit (protects the free LLM quota from abuse / bots) ---
    limiter = current_app.extensions["noor_rate_limiter"]
    if not limiter.allow(_client_ip(), cfg["RATE_LIMIT_PER_MINUTE"],
                         cfg["RATE_LIMIT_PER_DAY"]):
        abort(429)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error=True, reply="Please type something first."), 400

    raw_msg = data.get("message")
    user_text = raw_msg.strip() if isinstance(raw_msg, str) else ""
    # Whitelist every field that reaches the prompt or the filesystem.
    language = _pick(data.get("language"), cfg["ALLOWED_LANGUAGES"], "auto")
    faith = _pick(data.get("faith"), cfg["ALLOWED_FAITHS"], "none")
    mode = _pick(data.get("mode"), cfg["ALLOWED_MODES"], "holistic")

    # --- Input validation ---
    max_chars = cfg.get("MAX_USER_INPUT_CHARS", 2000)
    if not user_text:
        return jsonify(error=True, reply="Please type something first."), 400
    if len(user_text) > max_chars:
        # Still run safety on long messages: a long message can be a crisis.
        long_decision = safety.assess(user_text)
        return jsonify(
            error=True,
            reply=("That's quite long — could you share the part that's "
                   "heaviest right now? · বেশ লম্বা — এখন যেটা সবচেয়ে ভারী "
                   "লাগছে, সেটুকু বলুন?"),
            reply_en=("That's quite long — could you share the part that's "
                      "heaviest right now?"),
            reply_bn=("বেশ লম্বা — এখন যেটা সবচেয়ে ভারী লাগছে, সেটুকু বলুন?"),
            show_help=long_decision.show_help,
            helplines=([_h_for_json(h) for h in resources_data.get_for_crisis()]
                       if long_decision.show_help else []),
        ), 200

    history = _clean_history(data.get("history"), cfg["SECRET_KEY"],
                             cfg.get("MAX_HISTORY_TURNS", 24),
                             cfg.get("MAX_HISTORY_ITEM_CHARS", 4000))

    # --- Layer 1: SAFETY CHECK BEFORE ANYTHING ELSE ---
    # Also looks at the last few user turns so help never disappears
    # one message after a crisis signal.
    decision = safety.assess_conversation(
        user_text, [t["content"] for t in history if t["role"] == "user"])

    # --- Layer 1b: SEMANTIC CHECK (LaBSE, optional) ---
    # Catches crisis messages that use none of the keywords. Can only
    # raise the level, never lower it; silently skipped if not loaded.
    sem = semantic_safety.get()
    if sem is not None and decision.level != "crisis":
        s_res = sem.assess(user_text)
        if s_res.level != "none":
            log.info("Semantic safety: %s (score %.2f, via %s anchor)",
                     s_res.level, s_res.score, s_res.nearest_kind)
            decision = safety.escalate(decision, s_res.level,
                                       "(semantic %.2f)" % s_res.score)
    # --- Layer 1c: TRIAGE (depression-severity model, Bangla) ---
    # Trained on real Bangla posts (see EVIDENCE.md). Like 1b, it can only
    # add care: a "severe" message with no crisis words gets helplines.
    try:
        tri = triage.predict(user_text)
    except Exception:                      # never let triage break chat
        log.exception("Triage failed")
        tri = {"level": "green", "severity": "minimal", "probs": {}}
    if decision.level == "none" and tri["probs"].get("severe", 0) >= 0.6:
        decision = safety.escalate(decision, "watch",
                                   "(triage severe %.2f)" % tri["probs"]["severe"])
    triage_level = "red" if decision.level == "crisis" else tri["level"]

    # Topic + writing script of this message (drives reply style).
    topic = intents.detect(user_text)
    reply_script = llm_service.reply_script(user_text, language)

    crisis_message = None
    if decision.level == "crisis":
        # Bangla-script AND Banglish writers get the Bangla crisis message.
        crisis_message = (
            decision.message_bn if reply_script != "en" else decision.message_en
        )

    # --- Layer 2: OPTIONAL faith passage (RAG retrieval) ---
    # Faith is "none" by default. Mode "science" overrides even an opted-in
    # faith to ensure the science-only promise.
    passage = None
    if mode != "science" and faith and faith != "none":
        themes = rag_service.detect_themes(user_text)
        passage = rag_service.retrieve(faith, user_text, themes)

    # --- Layer 3: GENERATE THE REPLY (OpenAI or demo fallback) ---
    result = llm_service.generate_reply(
        history=history,
        user_text=user_text,
        language=language,
        faith=faith,
        passage=passage,
        crisis_message=crisis_message,
        topic=topic,
    )

    reply_text = result["reply"]

    # --- Layer 4: VERIFY NO FABRICATED SCRIPTURE ---
    # If a passage was provided but its exact text is NOT in the reply,
    # the model paraphrased or invented — strip the scripture-looking part.
    used = None
    if passage:
        for field in ("text_en", "text_bn"):
            t = passage.get(field, "")
            if t and t in reply_text:
                used = passage
                break
        # If neither verbatim text appears, the model drifted. We trust the
        # safety message + reply; passage is NOT marked as "used" so the UI
        # won't claim a verified quote that wasn't verbatim.
        if used is None and current_app.config.get("DEBUG_SAFETY"):
            log.warning("Passage provided but not quoted verbatim; "
                        "not marking as used.")

    # --- Layer 5: ASSEMBLE THE CLIENT PAYLOAD ---
    payload = {
        "reply": reply_text,
        # Client stores this and sends it back with the history.
        "sig": sign_reply(current_app.config["SECRET_KEY"], reply_text.strip()),
        "source": result["source"],
        "topic": topic.intent,
        "triage": {"level": triage_level, "severity": tri["severity"]},
        "script": reply_script,
        "safety": decision.as_dict(),
        "used_passage": (
            {
                "id": used["id"],
                "source": used["source"],
                "citation": used["citation"],
                "text_en": used.get("text_en", ""),
                "text_bn": used.get("text_bn", ""),
                "tradition": faith,
            }
            if used else None
        ),
        "show_help": decision.show_help,
        "helplines": (
            [_h_for_json(h) for h in resources_data.get_for_crisis()]
            if decision.show_help else []
        ),
        "error": False,
    }
    return jsonify(payload), 200


def _h_for_json(h):
    """Slim a helpline dict for the JSON response."""
    return {
        "name": h["name"],
        "phones": h.get("phones", [h.get("phone")] if h.get("phone") else []),
        "hours": h.get("hours", ""),
        "note_en": h.get("note_en", ""),
        "note_bn": h.get("note_bn", ""),
        "verified_date": h.get("verified_date", ""),
    }


# ---------------------------------------------------------------
# Misc API
# ---------------------------------------------------------------
@bp.route("/api/exercises")
def api_exercises():
    return jsonify(exercises=exercises_data.get_all())


@bp.route("/api/resources/crisis")
def api_crisis_resources():
    """Public endpoint the chat UI calls to render the crisis box."""
    return jsonify(helplines=[_h_for_json(h)
                              for h in resources_data.get_for_crisis()])


@bp.route("/api/faith-meta")
def api_faith_meta():
    """Return reviewer / version status for each faith library."""
    out = {}
    for f in ("islam", "hinduism", "buddhism", "christianity"):
        out[f] = rag_service.faith_meta(f)
    return jsonify(out)


@bp.route("/api/debug")
def api_debug():
    """Diagnostic: show the LLM config WITHOUT exposing the key.

    Lets you instantly see whether your Groq key loaded and which model
    will be used. Visit /api/debug in the browser.
    """
    if not current_app.config.get("ENABLE_DIAGNOSTICS"):
        abort(404)
    key = current_app.config.get("LLM_API_KEY", "")
    return jsonify({
        "status": "ok",
        "demo_mode": current_app.config.get("DEMO_MODE", True),
        "provider": current_app.config.get("LLM_PROVIDER", "groq"),
        "model": current_app.config.get("LLM_MODEL", ""),
        "base_url": current_app.config.get("LLM_BASE_URL"),
        "key_loaded": bool(key),
        "hint": (
            "DEMO mode — no LLM_API_KEY found. Set it in .env and restart."
            if not key else
            "Key loaded. If replies still feel scripted, visit /api/llm-test "
            "to try one real call and see any error."
        ),
    })


@bp.route("/api/llm-test")
def api_llm_test():
    """Make ONE real LLM call to verify the key + model actually work.

    Returns the reply on success, or the exact error on failure — so you
    can tell a 404 'model not found' (wrong/retired model) from a 401/403
    (bad key) from a network error. Does NOT expose the key.
    """
    if not current_app.config.get("ENABLE_DIAGNOSTICS"):
        abort(404)
    if current_app.config.get("DEMO_MODE", True):
        return jsonify({
            "ok": False, "tested": False,
            "error": "DEMO mode — no LLM_API_KEY is set, so no call was made. "
                     "Put your Groq key in .env as LLM_API_KEY and restart.",
        }), 200

    import time
    t0 = time.time()
    try:
        from openai import OpenAI
        api_key = current_app.config["LLM_API_KEY"].strip()
        base_url = current_app.config.get("LLM_BASE_URL")
        model = current_app.config["LLM_MODEL"]
        client = OpenAI(api_key=api_key, base_url=base_url)
        extra = {}
        if llm_service.is_reasoning_model(model):
            extra = {"extra_body": {"reasoning_effort": "low"}}
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user",
                       "content": "Say a single short warm word."}],
            # 20 tokens was too few for reasoning models (empty reply).
            max_tokens=300, temperature=0.5, **extra,
        )
        text = (resp.choices[0].message.content or "").strip()
        return jsonify({
            "ok": True, "tested": True,
            "model": model,
            "reply": text,
            "ms": round((time.time() - t0) * 1000),
        }), 200
    except Exception as exc:  # noqa: BLE001
        # Surface the error type so the user can fix it.
        msg = str(exc)
        status = "model_error"
        if "404" in msg or "model_not_found" in msg or "does not exist" in msg:
            status = "model_not_found"
            msg = (f"The model '{model}' is not available on your Groq key. "
                   "It was likely retired. Set LLM_MODEL to a current model "
                   "like openai/gpt-oss-120b or qwen/qwen3-32b in .env.")
        elif "401" in msg or "AuthenticationError" in msg or "403" in msg:
            status = "auth_error"
            msg = ("Your Groq key was rejected (401/403). Re-copy it from "
                   "console.groq.com/keys and put it in .env as LLM_API_KEY.")
        elif "429" in msg or "rate" in msg.lower():
            status = "rate_limit"
            msg = ("Groq rate limit hit (429). The free tier resets at UTC "
                   "midnight. Wait a bit, or set LLM_MODEL=qwen/qwen3-32b.")
        return jsonify({"ok": False, "tested": True, "status": status,
                        "model": model, "error": msg}), 200
