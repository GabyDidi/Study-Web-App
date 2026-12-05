"""Admin key check, anonymous client id, and a small in-memory rate limiter."""
import hmac
import re
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from .accounts import optional_user
from .models import User

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def require_admin(request: Request, x_admin_key: Annotated[str | None, Header()] = None) -> None:
    configured = request.app.state.settings.admin_key
    if not configured:
        # Fail closed: no key configured means no admin access at all.
        raise HTTPException(503, "Admin access is not configured on this server.")
    # compare_digest avoids leaking the key through response timing
    if not x_admin_key or not hmac.compare_digest(x_admin_key.encode(), configured.encode()):
        raise HTTPException(401, "Invalid admin key.")


def optional_client_id(x_client_id: Annotated[str | None, Header()] = None) -> str | None:
    if x_client_id is None:
        return None
    if not _CLIENT_ID_RE.match(x_client_id):
        raise HTTPException(400, "X-Client-Id must be 8-64 characters: letters, digits, '-' or '_'.")
    return x_client_id


def required_client_id(client_id: Annotated[str | None, Depends(optional_client_id)]) -> str:
    if client_id is None:
        raise HTTPException(400, "Missing X-Client-Id header.")
    return client_id


class RateLimiter:
    """Sliding-window limiter keyed by client IP. In-memory, so it is per process;
    use a shared store (Redis) or a reverse proxy limit if you run several workers."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window: float = 60.0) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


def write_rate_limit(request: Request, user: Annotated[User | None, Depends(optional_user)]) -> None:
    limit = request.app.state.settings.rate_limit_writes_per_min
    if limit <= 0:
        return
    # Logged in: count per account, because a whole campus can share one Wi-Fi IP address.
    # Not logged in: count per IP, as before.
    if user is not None:
        key = f"user:{user.id}"
    else:
        key = "ip:" + (request.client.host if request.client else "unknown")
    if not request.app.state.limiter.check(key, limit):
        raise HTTPException(429, "Too many requests. Please wait a minute and try again.",
                            headers={"Retry-After": "60"})
