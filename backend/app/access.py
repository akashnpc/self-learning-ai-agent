"""Optional shared-password gate for the whole API.

When `ACCESS_PASSWORD` is set, every /api route except /api/health requires the header
`X-Access-Password`. The comparison is constant-time and repeated wrong guesses from one
client are rate limited. When the variable is empty the gate is not installed at all.
"""

import hashlib
import hmac
import time
from collections import defaultdict, deque

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import Settings

MAX_FAILED_ATTEMPTS = 10
WINDOW_SECONDS = 300
PUBLIC_PATHS = {"/api/health"}
HEADER = "x-access-password"


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8", errors="ignore")).digest()


def _client_key(request: Request) -> str:
    # Behind a reverse proxy (Render) the proxy appends the real client address as the LAST
    # X-Forwarded-For entry; earlier entries are client-supplied and must not be trusted.
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def install_access_gate(app: FastAPI, settings: Settings) -> bool:
    """Registers the gate middleware. Returns True when a password is required."""
    if not settings.access_password:
        return False
    expected = _digest(settings.access_password)
    failures: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def access_gate(request: Request, call_next):
        path = request.url.path
        # CORS preflights carry no credentials; non-API paths (docs) expose no data.
        if request.method == "OPTIONS" or not path.startswith("/api") or path in PUBLIC_PATHS:
            return await call_next(request)

        key = _client_key(request)
        now = time.monotonic()
        attempts = failures[key]
        while attempts and now - attempts[0] > WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= MAX_FAILED_ATTEMPTS:
            return _error(429, "rate_limited", "Too many wrong passwords. Try again in a few minutes.")

        supplied = request.headers.get(HEADER, "")
        if not supplied:
            return _error(401, "unauthorized", "Access password required.")
        if not hmac.compare_digest(_digest(supplied), expected):
            attempts.append(now)
            return _error(401, "unauthorized", "Wrong access password.")
        failures.pop(key, None)
        return await call_next(request)

    return True
