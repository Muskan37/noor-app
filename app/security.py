"""Project Noor — small security helpers (no extra dependencies).

- security_headers(): CSP, anti-clickjacking, nosniff, referrer policy, HSTS
- RateLimiter: per-IP sliding-window limiter for the chat API
- sign_reply() / verify_reply(): HMAC so the server only trusts assistant
  turns in the history that it actually produced (stops forged
  "assistant" messages being injected into the LLM prompt).
"""
from __future__ import annotations
import hashlib
import hmac
import threading
import time
from collections import defaultdict, deque

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    # 'unsafe-inline' for styles only because templates use style="" attrs.
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "manifest-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; "
    "frame-ancestors 'none'"
)


def security_headers(response, is_https: bool):
    h = response.headers
    h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy",
                 "camera=(), microphone=(), geolocation=(), interest-cohort=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if is_https:
        h.setdefault("Strict-Transport-Security",
                     "max-age=31536000; includeSubDomains")
    # Chat replies are personal; never let a shared cache keep them.
    if response.mimetype == "application/json":
        h.setdefault("Cache-Control", "no-store")
    h.pop("Server", None)
    return response


class RateLimiter:
    """In-memory sliding window. Per gunicorn worker, which is fine for a
    small MVP (2 workers => effective limit up to 2x). For many workers or
    instances, switch to Flask-Limiter with Redis."""

    def __init__(self):
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, per_minute: int, per_day: int) -> bool:
        now = time.time()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > 86400:
                q.popleft()
            last_min = sum(1 for t in q if now - t <= 60)
            if last_min >= per_minute or len(q) >= per_day:
                return False
            q.append(now)
            # Keep memory bounded if many IPs show up.
            if len(self._hits) > 50000:
                self._hits.clear()
            return True


def _key(secret: str) -> bytes:
    return hashlib.sha256(("noor-reply-sig:" + secret).encode()).digest()


def sign_reply(secret: str, text: str) -> str:
    return hmac.new(_key(secret), text.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_reply(secret: str, text: str, sig) -> bool:
    if not isinstance(sig, str) or len(sig) != 64:
        return False
    return hmac.compare_digest(sign_reply(secret, text), sig)
