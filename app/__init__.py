"""Project Noor — Flask application factory.

This package contains the whole app. The entry point is `run.py`,
which calls `create_app()`.

Structure:
    app/__init__.py      -> create_app() factory
    app/config.py        -> configuration
    app/routes.py        -> all URL routes
    app/safety.py        -> crisis detection (Bangla + English)
    app/llm_service.py   -> OpenAI client (with demo-mode fallback)
    app/rag_service.py   -> faith-filtered content retrieval
    app/content/         -> verified scripture libraries (4 faiths)

Templates and static assets live at the project root (next to run.py),
NOT inside the `app/` package, so we point Flask at them explicitly.
"""
import logging
import os
import secrets
from pathlib import Path
from flask import Flask, jsonify, request, render_template
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from .config import Config
from .security import security_headers, RateLimiter

# Project root = parent of this `app/` package.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_TEMPLATE_DIR = _PROJECT_ROOT / "templates"
_STATIC_DIR = _PROJECT_ROOT / "static"


def create_app(config_class=Config):
    app = Flask(
        __name__,
        template_folder=str(_TEMPLATE_DIR),
        static_folder=str(_STATIC_DIR),
        instance_relative_config=False,
    )
    app.config.from_object(config_class)

    # SECRET_KEY now signs assistant replies, so a guessable default is not
    # acceptable. If none (or the placeholder) is set, use a random one
    # (replies from before a restart simply stop being trusted).
    if app.config.get("SECRET_KEY") in (None, "", "dev-only-change-me-in-production",
                                        "change-me-to-a-long-random-string"):
        app.logger.warning("SECRET_KEY not set — using a random per-process key. "
                           "Set SECRET_KEY in the environment for production.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)

    # The live site had a 112-character key (Groq keys are ~56): usually
    # the key was pasted twice. Warn loudly in the logs instead of failing
    # silently into DEMO replies.
    key = app.config.get("LLM_API_KEY", "")
    if key and app.config.get("LLM_PROVIDER") == "groq" and (
            len(key) > 80 or key.count("gsk_") > 1 or any(c.isspace() for c in key)):
        app.logger.warning("LLM_API_KEY looks malformed (length %d). Was it pasted "
                           "twice or with spaces? Re-copy it from console.groq.com/keys.",
                           len(key))

    # Behind Render's proxy: trust X-Forwarded-For / -Proto from ONE hop so
    # rate limiting sees the real client IP and HSTS knows it is HTTPS.
    n = app.config.get("TRUSTED_PROXIES", 1)
    if n > 0:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=0)

    app.extensions["noor_rate_limiter"] = RateLimiter()

    # Optional LaBSE semantic safety layer (SEMANTIC_SAFETY=1). Loads in a
    # background thread; until it's ready the keyword layer works alone.
    if not app.config.get("TESTING"):
        from . import semantic_safety
        semantic_safety.init_from_env(app)

    @app.after_request
    def _add_security_headers(resp):
        return security_headers(resp, is_https=request.is_secure)

    # Register the blueprint that holds all routes.
    from .routes import bp as main_bp
    app.register_blueprint(main_bp)

    # Make the LLM status available to every template (footer badge).
    @app.context_processor
    def inject_llm_status():
        return {
            "demo_mode": app.config.get("DEMO_MODE", True),
            "llm_provider": app.config.get("LLM_PROVIDER", "groq"),
            "llm_model": app.config.get("LLM_MODEL", ""),
        }

    # Simple health check for Render.
    @app.route("/health")
    def health():
        return jsonify(status="ok", demo_mode=app.config["DEMO_MODE"])

    # Central error handlers. API routes always get JSON; pages get HTML.
    def _wants_json():
        return request.path.startswith("/api/")

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if _wants_json():
            msgs = {
                400: "That request didn't look right. Please try again.",
                404: "Not found.",
                405: "Method not allowed.",
                413: "That message is too long. Please send a shorter one.",
                429: ("You're sending messages very fast. Please wait a "
                      "minute. If you are in crisis, the helplines are on "
                      "the Resources page — call 999 if in danger."),
            }
            return jsonify(error=True, reply=msgs.get(exc.code, exc.name)), exc.code
        return render_template("error.html", code=exc.code,
                               message_en=exc.name,
                               message_bn="কিছু একটা ঠিক হয়নি।"), exc.code

    @app.errorhandler(Exception)
    def internal_error(exc):
        # Log the real error for you; show the user something kind.
        logging.getLogger("noor").exception("Unhandled error: %s", exc)
        return (
            jsonify(
                reply=(
                    "I'm sorry — something went wrong on my side. "
                    "Please try again in a moment. "
                    "If you are in crisis right now, please tap the "
                    "red button below to see helplines."
                ),
                error=True,
            ),
            200,  # return 200 so the chat UI still renders the message
        )

    return app
