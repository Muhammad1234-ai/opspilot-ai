import os

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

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


def get_connection() -> psycopg.Connection:
    """Create a PostgreSQL connection returning rows as dictionaries."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL is not set in .env")
    return psycopg.connect(database_url, row_factory=dict_row)


def init_db() -> None:
    """Create employees, tickets, and access_logs tables if they do not exist."""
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
                "TRUNCATE TABLE tickets, access_logs, employees RESTART IDENTITY CASCADE;"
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


if __name__ == "__main__":
    reset_db()
    employees = fetch_all_employees()
    print(f"Seeded {len(employees)} employees.")
    print("Sample employee:", fetch_employee("EMP-301"))

    sample_ticket = create_ticket(
        emp_id="EMP-201",
        category="Infrastructure",
        priority="P1",
        summary="Production payment API returning HTTP 500 for all users.",
        assigned_team="DevOps",
    )
    print("Created ticket:", sample_ticket)

    sample_log = log_access_decision(
        emp_id="EMP-101",
        resource="prod_db",
        decision="denied",
        reason="Clearance level 1 is insufficient for production database access.",
    )
    print("Logged access:", sample_log)