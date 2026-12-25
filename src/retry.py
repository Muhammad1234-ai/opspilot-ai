import time
from typing import Callable, TypeVar

T = TypeVar("T")

TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


def _extract_status_code(exc: Exception) -> int | None:
    """Read HTTP status code from google-genai (.code) or openai (.status_code) errors."""
    for attr in ("code", "status_code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    return None


def _is_transient_network_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    return any(
        token in name
        for token in ("timeout", "connection", "unavailable", "ratelimit")
    )


def call_with_retry(
    func: Callable[[], T],
    max_retries: int = 2,
    base_delay: float = 2.0,
    rate_limit_delay: float = 8.0,
) -> T:
    """Run an API call with adaptive backoff for 429 rate limits and 5xx errors."""
    attempt = 0
    while True:
        try:
            return func()
        except Exception as exc:
            status_code = _extract_status_code(exc)
            is_retryable = (
                status_code in TRANSIENT_STATUS_CODES
                or _is_transient_network_error(exc)
            )
            if not is_retryable or attempt >= max_retries:
                raise

            if status_code == 429:
                wait_seconds = rate_limit_delay * (attempt + 1)
            else:
                wait_seconds = base_delay * (2**attempt)

            label = f"HTTP {status_code}" if status_code else type(exc).__name__
            print(
                f"  [RETRY] Transient error ({label}). "
                f"Waiting {wait_seconds:.0f}s (attempt {attempt + 1}/{max_retries})..."
            )
            time.sleep(wait_seconds)
            attempt += 1
