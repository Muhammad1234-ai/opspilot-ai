from datetime import datetime, timezone
import json
import logging
import sys


def _build_json_logger() -> logging.Logger:
    logger = logging.getLogger("opspilot.observability")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


_logger = _build_json_logger()


def log_event(event: str, level: str = "INFO", **fields) -> None:
    """Emit a single-line structured JSON log record for cloud log aggregators."""
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "event": event,
        **fields,
    }
    line = json.dumps(payload, default=str, ensure_ascii=False)
    if level == "ERROR":
        _logger.error(line)
    elif level == "WARNING":
        _logger.warning(line)
    else:
        _logger.info(line)


def log_http_request(
    *,
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    latency_ms: float,
    client_ip: str,
    error: str | None = None,
) -> None:
    """Log completed HTTP request telemetry as structured JSON."""
    level = "ERROR" if status_code >= 500 else "WARNING" if status_code >= 400 else "INFO"
    fields = {
        "request_id": request_id,
        "method": method,
        "path": path,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "client_ip": client_ip,
    }
    if error:
        fields["error"] = error
    log_event("http_request", level=level, **fields)
