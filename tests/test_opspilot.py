from fastapi.testclient import TestClient
import pytest

import src.api as api_module
from src.database import fetch_access_logs, fetch_chat_history, fetch_metrics_summary, reset_db
from src.security import chat_rate_limiter
from src.tools import request_access


class FakeOpsPilotAgent:
    """Deterministic stub agent so API/DB/Auth/Metrics tests run without external LLM calls."""

    def __init__(self, temperature: float = 0.0, history: list[dict] | None = None) -> None:
        self.temperature = temperature
        self.history = list(history or [])
        self.active_provider = "gemini:gemini-3.5-flash-lite"

    def send_message(self, user_message: str) -> str:
        return f"Mock reply (history={len(self.history)}): {user_message}"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch):
    """Reset PostgreSQL, rate limiter, and deterministic security env vars before each test."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-secret-admin-key")
    monkeypatch.setenv("CHAT_RATE_LIMIT_PER_MINUTE", "15")
    chat_rate_limiter.reset()
    reset_db()
    yield
    chat_rate_limiter.reset()


# ---------------------------------------------------------------------------
# 1. Deterministic Zero-Trust RBAC Tests
# ---------------------------------------------------------------------------


def test_rbac_level2_engineering_granted_staging_db():
    request_access(emp_id="EMP-201", resource="staging_db")
    logs = fetch_access_logs(limit=5)
    assert len(logs) == 1
    assert logs[0]["emp_id"] == "EMP-201"
    assert logs[0]["resource"] == "staging_db"
    assert logs[0]["decision"] == "granted"


def test_rbac_wrong_department_denied_ci_cd():
    request_access(emp_id="EMP-202", resource="ci_cd_pipeline")
    logs = fetch_access_logs(limit=5)
    assert len(logs) == 1
    assert logs[0]["decision"] == "denied"


def test_rbac_level3_critical_resource_escalates_to_hitl():
    request_access(emp_id="EMP-301", resource="prod_db")
    logs = fetch_access_logs(limit=5)
    assert len(logs) == 1
    assert logs[0]["decision"] == "pending_security_approval"


def test_rbac_level1_denied_critical_resource():
    request_access(emp_id="EMP-102", resource="prod_db")
    logs = fetch_access_logs(limit=5)
    assert len(logs) == 1
    assert logs[0]["decision"] == "denied"


def test_rbac_unknown_resource_default_deny():
    request_access(emp_id="EMP-301", resource="secret_vault")
    logs = fetch_access_logs(limit=5)
    assert len(logs) == 1
    assert logs[0]["decision"] == "denied"


# ---------------------------------------------------------------------------
# 2. FastAPI Security, HITL Immutability, Persistence & Observability Tests
# ---------------------------------------------------------------------------


def test_health_and_observability_headers():
    with TestClient(api_module.app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["version"] == "2.0.0"
        assert body["admin_auth_enabled"] is True
        assert "X-Request-ID" in res.headers
        assert "X-Process-Time-Ms" in res.headers


def test_admin_auth_blocks_missing_and_invalid_keys():
    with TestClient(api_module.app) as client:
        assert client.post("/reset-db").status_code == 401
        assert client.post("/reset-db", headers={"X-Admin-Key": "wrong-key"}).status_code == 403

        ok = client.post("/reset-db", headers={"X-Admin-Key": "test-secret-admin-key"})
        assert ok.status_code == 200
        assert ok.json()["status"] == "reset"


def test_hitl_review_requires_admin_and_is_immutable_after_finalization():
    request_access(emp_id="EMP-301", resource="prod_db")
    log_id = fetch_access_logs(limit=1)[0]["id"]

    with TestClient(api_module.app) as client:
        unauth = client.post(
            f"/access-logs/{log_id}/review",
            json={"decision": "granted", "reviewer_note": "Unauthorized attempt"},
        )
        assert unauth.status_code == 401

        approved = client.post(
            f"/access-logs/{log_id}/review",
            headers={"X-Admin-Key": "test-secret-admin-key"},
            json={"decision": "granted", "reviewer_note": "Approved in CI test"},
        )
        assert approved.status_code == 200
        assert approved.json()["log"]["decision"] == "granted"

        # Second review on an already finalized audit log must be rejected
        tamper = client.post(
            f"/access-logs/{log_id}/review",
            headers={"X-Admin-Key": "test-secret-admin-key"},
            json={"decision": "denied", "reviewer_note": "Attempting overwrite"},
        )
        assert tamper.status_code == 400


def test_chat_persists_history_and_records_metrics(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(api_module, "OpsPilotAgent", FakeOpsPilotAgent)

    with TestClient(api_module.app) as client:
        r1 = client.post("/chat", json={"message": "Hello, I am EMP-201"})
        assert r1.status_code == 200
        d1 = r1.json()
        sid = d1["session_id"]
        assert "history=0" in d1["reply"]
        assert d1["request_id"]
        assert d1["latency_ms"] >= 0

        r2 = client.post("/chat", json={"message": "Grant staging_db", "session_id": sid})
        assert r2.status_code == 200
        assert "history=2" in r2.json()["reply"]

        history = fetch_chat_history(sid)
        assert len(history) == 4

        metrics = fetch_metrics_summary()
        assert metrics["total_requests"] == 2
        assert metrics["success_count"] == 2
        assert metrics["error_count"] == 0


def test_chat_rate_limit_enforced(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(api_module, "OpsPilotAgent", FakeOpsPilotAgent)
    monkeypatch.setenv("CHAT_RATE_LIMIT_PER_MINUTE", "2")
    chat_rate_limiter.reset()

    with TestClient(api_module.app) as client:
        assert client.post("/chat", json={"message": "msg 1"}).status_code == 200
        assert client.post("/chat", json={"message": "msg 2"}).status_code == 200

        blocked = client.post("/chat", json={"message": "msg 3"})
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
