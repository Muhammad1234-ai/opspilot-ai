import atexit
import os

from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()

SEED_EMPLOYEES = [
    # Clearance Level 1: Intern / Junior / Non-technical
    ("EMP-101", "Ali Karimov", "Junior Developer", "Engineering", 1),
    ("EMP-102", "Dilnoza Tursunova", "Marketing Specialist", "Marketing", 1),
    ("EMP-103", "Jasur Bekmurodov", "QA Intern", "Engineering", 1),
    ("EMP-104", "Madina Xolmatova", "HR Coordinator", "HR", 1),
    # Clearance Level 2: Middle / Specialist
    ("EMP-201", "Malika Rustamova", "Backend Engineer", "Engineering", 2),
    ("EMP-202", "Bobur Toshmatov", "Data Analyst", "Data", 2),
    ("EMP-203", "Azizbek Rahimov", "Frontend Engineer", "Engineering", 2),
    ("EMP-204", "Kamola Saidova", "Financial Controller", "Finance", 2),
    # Clearance Level 3: Senior / Lead
    ("EMP-301", "Sardor Alimov", "Senior DevOps Engineer", "Infrastructure", 3),
    ("EMP-302", "Timur Nurmatov", "Lead Security Architect", "Security", 3),
]

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    """Lazy-initialize and return the shared PostgreSQL connection pool."""
    global _pool
    if _pool is None:
        database_url = os.getenv("DATABASE_URL", "").strip()
        if not database_url:
            raise ValueError("DATABASE_URL is not set in .env")
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql://", 1)
        _pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=10,
            max_idle=240,
            check=ConnectionPool.check_connection,
            kwargs={"row_factory": dict_row},
            open=True,
        )
    return _pool


def close_pool() -> None:
    """Close the shared connection pool cleanly on shutdown."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


atexit.register(close_pool)


def get_connection():
    """Borrow a pooled PostgreSQL connection with dict_row and transaction context."""
    return get_pool().connection()


def init_db() -> None:
    """Create employees, tickets, access_logs, chat_messages, and request_metrics tables."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS employees (
                    emp_id VARCHAR(32) PRIMARY KEY,
                    full_name VARCHAR(120) NOT NULL,
                    role VARCHAR(100) NOT NULL,
                    department VARCHAR(80) NOT NULL,
                    clearance_level INTEGER NOT NULL CHECK (clearance_level IN (1, 2, 3))
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id SERIAL PRIMARY KEY,
                    emp_id VARCHAR(32) NOT NULL REFERENCES employees(emp_id),
                    category VARCHAR(60) NOT NULL,
                    priority VARCHAR(10) NOT NULL CHECK (priority IN ('P1', 'P2', 'P3')),
                    summary TEXT NOT NULL,
                    assigned_team VARCHAR(80) NOT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'open',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS access_logs (
                    id SERIAL PRIMARY KEY,
                    emp_id VARCHAR(32) NOT NULL,
                    resource VARCHAR(80) NOT NULL,
                    decision VARCHAR(40) NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id SERIAL PRIMARY KEY,
                    session_id VARCHAR(64) NOT NULL,
                    role VARCHAR(16) NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    provider VARCHAR(100),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_chat_messages_session_id
                ON chat_messages (session_id, id);
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS request_metrics (
                    id SERIAL PRIMARY KEY,
                    request_id VARCHAR(32) NOT NULL,
                    session_id VARCHAR(64) NOT NULL,
                    provider VARCHAR(100) NOT NULL,
                    status_code INTEGER NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    fallback_used BOOLEAN NOT NULL DEFAULT FALSE,
                    error_message TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )


def seed_data() -> None:
    """Insert the 10 initial employees safely without overwriting existing rows."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO employees (emp_id, full_name, role, department, clearance_level)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (emp_id) DO NOTHING;
                """,
                SEED_EMPLOYEES,
            )


def reset_db() -> None:
    """Clear all tables, reset serial IDs, and re-seed the 10 employees."""
    init_db()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE TABLE tickets, access_logs, chat_messages, request_metrics, employees "
                "RESTART IDENTITY CASCADE;"
            )
    seed_data()


def fetch_employee(emp_id: str) -> dict | None:
    """Fetch a single employee record by ID."""
    clean_id = emp_id.strip().upper()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT emp_id, full_name, role, department, clearance_level
                FROM employees
                WHERE emp_id = %s;
                """,
                (clean_id,),
            )
            return cur.fetchone()


def fetch_all_employees() -> list[dict]:
    """Return all employees sorted by emp_id."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT emp_id, full_name, role, department, clearance_level
                FROM employees
                ORDER BY emp_id;
                """
            )
            return cur.fetchall()


def create_ticket(
    emp_id: str,
    category: str,
    priority: str,
    summary: str,
    assigned_team: str,
) -> dict:
    """Insert a new IT support ticket and return the created row."""
    clean_id = emp_id.strip().upper()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tickets (emp_id, category, priority, summary, assigned_team)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING ticket_id, emp_id, category, priority, summary, assigned_team, status, created_at;
                """,
                (clean_id, category, priority, summary, assigned_team),
            )
            return cur.fetchone()


def fetch_tickets(limit: int = 20) -> list[dict]:
    """Return the most recent IT support tickets."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ticket_id, emp_id, category, priority, summary, assigned_team, status, created_at
                FROM tickets
                ORDER BY ticket_id DESC
                LIMIT %s;
                """,
                (limit,),
            )
            return cur.fetchall()


def log_access_decision(
    emp_id: str,
    resource: str,
    decision: str,
    reason: str,
) -> dict:
    """Record an RBAC access decision in access_logs and return the created row."""
    clean_id = emp_id.strip().upper()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO access_logs (emp_id, resource, decision, reason)
                VALUES (%s, %s, %s, %s)
                RETURNING id, emp_id, resource, decision, reason, created_at;
                """,
                (clean_id, resource, decision, reason),
            )
            return cur.fetchone()


def fetch_access_logs(limit: int = 20) -> list[dict]:
    """Return the most recent RBAC access audit logs."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, emp_id, resource, decision, reason, created_at
                FROM access_logs
                ORDER BY id DESC
                LIMIT %s;
                """,
                (limit,),
            )
            return cur.fetchall()


def review_access_request(
    log_id: int,
    decision: str,
    reviewer_note: str = "",
) -> dict | None:
    """Finalize a pending_security_approval access log as granted or denied."""
    if decision not in ("granted", "denied"):
        raise ValueError("Decision must be 'granted' or 'denied'.")

    clean_note = (reviewer_note or "").replace("\n", " ").strip()[:200]
    suffix = (
        f" | Security Team review ({decision}): {clean_note}"
        if clean_note
        else f" | Security Team review: manually {decision}."
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE access_logs
                SET decision = %s,
                    reason = reason || %s
                WHERE id = %s AND decision = 'pending_security_approval'
                RETURNING id, emp_id, resource, decision, reason, created_at;
                """,
                (decision, suffix, log_id),
            )
            return cur.fetchone()


def save_chat_turn(
    session_id: str,
    user_message: str,
    assistant_reply: str,
    provider: str,
) -> None:
    """Persist a completed user/assistant turn atomically in PostgreSQL."""
    clean_sid = session_id.strip()[:64]
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO chat_messages (session_id, role, content, provider)
                VALUES (%s, %s, %s, %s);
                """,
                [
                    (clean_sid, "user", user_message, None),
                    (clean_sid, "assistant", assistant_reply, provider[:100]),
                ],
            )


def fetch_chat_history(session_id: str, limit: int = 40) -> list[dict]:
    """Return the most recent messages for a session in chronological order."""
    clean_sid = session_id.strip()[:64]
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, session_id, role, content, provider, created_at
                FROM (
                    SELECT id, session_id, role, content, provider, created_at
                    FROM chat_messages
                    WHERE session_id = %s
                    ORDER BY id DESC
                    LIMIT %s
                ) AS recent
                ORDER BY id ASC;
                """,
                (clean_sid, limit),
            )
            return cur.fetchall()


def delete_chat_history(session_id: str) -> int:
    """Delete all persisted messages for a session and return deleted row count."""
    clean_sid = session_id.strip()[:64]
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM chat_messages WHERE session_id = %s;",
                (clean_sid,),
            )
            return cur.rowcount


def count_stored_sessions() -> int:
    """Return the number of distinct chat sessions persisted in PostgreSQL."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(DISTINCT session_id) AS total FROM chat_messages;")
            row = cur.fetchone()
            return int(row["total"]) if row else 0


def record_request_metric(
    *,
    request_id: str,
    session_id: str,
    provider: str,
    status_code: int,
    latency_ms: int,
    fallback_used: bool = False,
    error_message: str | None = None,
) -> None:
    """Store per-request AI execution telemetry in PostgreSQL."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO request_metrics (
                    request_id, session_id, provider, status_code,
                    latency_ms, fallback_used, error_message
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s);
                """,
                (
                    request_id[:32],
                    session_id[:64],
                    provider[:100],
                    status_code,
                    max(0, int(latency_ms)),
                    fallback_used,
                    error_message[:300] if error_message else None,
                ),
            )


def fetch_metrics_summary() -> dict:
    """Compute aggregate latency, reliability, and fallback KPIs from request_metrics."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*)::INT AS total_requests,
                    COUNT(*) FILTER (WHERE status_code < 400)::INT AS success_count,
                    COUNT(*) FILTER (WHERE status_code >= 400)::INT AS error_count,
                    COUNT(*) FILTER (WHERE fallback_used)::INT AS fallback_count,
                    COALESCE(ROUND(AVG(latency_ms)::numeric)::INT, 0) AS avg_latency_ms,
                    COALESCE(
                        ROUND(
                            (PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms))::numeric
                        )::INT,
                        0
                    ) AS p95_latency_ms
                FROM request_metrics;
                """
            )
            row = cur.fetchone() or {}

    total = int(row.get("total_requests", 0))
    success = int(row.get("success_count", 0))
    success_rate = round((success / total) * 100.0, 1) if total > 0 else 100.0

    return {
        "total_requests": total,
        "success_count": success,
        "error_count": int(row.get("error_count", 0)),
        "success_rate_pct": success_rate,
        "fallback_count": int(row.get("fallback_count", 0)),
        "avg_latency_ms": int(row.get("avg_latency_ms", 0)),
        "p95_latency_ms": int(row.get("p95_latency_ms", 0)),
    }


def fetch_recent_metrics(limit: int = 20) -> list[dict]:
    """Return the most recent /chat execution traces."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, request_id, session_id, provider, status_code,
                       latency_ms, fallback_used, error_message, created_at
                FROM request_metrics
                ORDER BY id DESC
                LIMIT %s;
                """,
                (limit,),
            )
            return cur.fetchall()


if __name__ == "__main__":
    reset_db()
    employees = fetch_all_employees()
    print(f"Seeded {len(employees)} employees via connection pool.")

    record_request_metric(
        request_id="req-demo-01",
        session_id="test-session-1",
        provider="gemini:gemini-3.5-flash-lite",
        status_code=200,
        latency_ms=640,
        fallback_used=False,
    )
    print("Metrics summary:", fetch_metrics_summary())
    reset_db()
