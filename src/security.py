from collections import deque
import hmac
import math
import os
import threading
import time

from dotenv import load_dotenv
from fastapi import Header, HTTPException, Request, Response

load_dotenv()


def get_chat_rate_limit() -> int:
    """Return max allowed /chat requests per minute per client IP."""
    raw = os.getenv("CHAT_RATE_LIMIT_PER_MINUTE", "15")
    try:
        return max(1, int(raw))
    except ValueError:
        return 15


def get_client_ip(request: Request) -> str:
    """Extract real client IP, honoring reverse-proxy X-Forwarded-For headers."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first_ip = forwarded.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def require_admin_key(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
) -> None:
    """Protect privileged endpoints using a constant-time X-Admin-Key check."""
    expected_key = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Admin authentication is not configured on the server (ADMIN_API_KEY missing).",
        )
    if not x_admin_key:
        raise HTTPException(
            status_code=401,
            detail="Missing X-Admin-Key header. Security Admin authentication required.",
        )
    if not hmac.compare_digest(x_admin_key.strip(), expected_key):
        raise HTTPException(
            status_code=403,
            detail="Invalid X-Admin-Key. Access denied.",
        )


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client IP."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, limit: int) -> tuple[bool, int, int]:
        """Return (allowed, remaining_requests, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, math.ceil(self.window_seconds - (now - bucket[0])))
                return False, 0, retry_after

            bucket.append(now)
            remaining = max(0, limit - len(bucket))
            return True, remaining, 0

    def reset(self) -> None:
        """Clear all rate-limit counters (useful for automated tests)."""
        with self._lock:
            self._buckets.clear()


chat_rate_limiter = SlidingWindowRateLimiter(window_seconds=60)


def enforce_chat_rate_limit(request: Request, response: Response) -> None:
    """FastAPI dependency enforcing per-IP sliding-window limits on /chat."""
    limit = get_chat_rate_limit()
    client_ip = get_client_ip(request)
    allowed, remaining, retry_after = chat_rate_limiter.check(client_ip, limit=limit)

    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Rate limit exceeded ({limit} requests per 60s). "
                f"Please retry in {retry_after}s."
            ),
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
