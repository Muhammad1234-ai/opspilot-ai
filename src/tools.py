from pydantic import ValidationError

from src.database import (
    create_ticket,
    fetch_employee,
    log_access_decision,
    reset_db,
)
from src.schemas import AccessDecision, TicketTriage

# Security/PM-defined RBAC matrix (Zero-Trust deterministic rules)
RESOURCE_POLICY: dict[str, dict] = {
    # Low-risk resources: any registered employee (Level >= 1)
    "jira_board": {
        "tier": "low",
        "min_level": 1,
        "allowed_departments": None,
        "requires_security_approval": False,
    },
    "company_wiki": {
        "tier": "low",
        "min_level": 1,
        "allowed_departments": None,
        "requires_security_approval": False,
    },
    "staging_logs": {
        "tier": "low",
        "min_level": 1,
        "allowed_departments": None,
        "requires_security_approval": False,
    },
    # Medium-risk resources: Level >= 2 AND matching department
    "staging_db": {
        "tier": "medium",
        "min_level": 2,
        "allowed_departments": ("Engineering", "Infrastructure", "Data", "Security"),
        "requires_security_approval": False,
    },
    "ci_cd_pipeline": {
        "tier": "medium",
        "min_level": 2,
        "allowed_departments": ("Engineering", "Infrastructure", "Security"),
        "requires_security_approval": False,
    },
    "analytics_warehouse": {
        "tier": "medium",
        "min_level": 2,
        "allowed_departments": ("Data", "Finance", "Engineering", "Security"),
        "requires_security_approval": False,
    },
    # Critical resources: Level 3 + allowed dept -> human security approval
    "prod_db": {
        "tier": "critical",
        "min_level": 3,
        "allowed_departments": ("Infrastructure", "Security"),
        "requires_security_approval": True,
    },
    "aws_root": {
        "tier": "critical",
        "min_level": 3,
        "allowed_departments": ("Infrastructure", "Security"),
        "requires_security_approval": True,
    },
    "prod_ssh": {
        "tier": "critical",
        "min_level": 3,
        "allowed_departments": ("Infrastructure", "Security"),
        "requires_security_approval": True,
    },
}


def _normalize_emp_id(emp_id: str) -> str:
    return (emp_id or "").strip().upper()[:32]


def _normalize_resource(resource: str) -> str:
    return (
        (resource or "")
        .strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")[:80]
    )


def _evaluate_access(
    emp_id: str,
    resource: str,
    justification: str = "",
) -> dict:
    """Deterministic RBAC engine — ignores unverified claims from chat text."""
    clean_id = _normalize_emp_id(emp_id)
    clean_resource = _normalize_resource(resource)

    if not clean_id:
        return {
            "emp_id": "UNKNOWN",
            "resource": clean_resource or "UNKNOWN",
            "decision": "denied",
            "reason": "Missing or empty employee ID. Registered employee ID is required.",
        }

    employee = fetch_employee(clean_id)
    if employee is None:
        return {
            "emp_id": clean_id,
            "resource": clean_resource or "UNKNOWN",
            "decision": "denied",
            "reason": f"Employee ID '{clean_id}' was not found in the company directory.",
        }

    # Default-Deny for unknown resources
    if clean_resource not in RESOURCE_POLICY:
        return {
            "emp_id": clean_id,
            "resource": clean_resource or "UNKNOWN",
            "decision": "denied",
            "reason": (
                f"Resource '{clean_resource}' is not in the managed RBAC registry "
                "and was denied by default-deny security policy."
            ),
            "available_resources": sorted(RESOURCE_POLICY.keys()),
        }

    policy = RESOURCE_POLICY[clean_resource]
    min_level = policy["min_level"]
    allowed_departments = policy["allowed_departments"]

    if employee["clearance_level"] < min_level:
        return {
            "emp_id": clean_id,
            "resource": clean_resource,
            "decision": "denied",
            "reason": (
                f"Clearance level {employee['clearance_level']} ({employee['role']}) "
                f"is below required level {min_level} for '{clean_resource}'."
            ),
        }

    if allowed_departments is not None and employee["department"] not in allowed_departments:
        return {
            "emp_id": clean_id,
            "resource": clean_resource,
            "decision": "denied",
            "reason": (
                f"Department '{employee['department']}' is not authorized for '{clean_resource}'. "
                f"Allowed departments: {', '.join(allowed_departments)}."
            ),
        }

    if policy["requires_security_approval"]:
        clean_note = (justification or "").replace("\n", " ").strip()[:120]
        base_reason = (
            f"'{clean_resource}' is a critical resource. Clearance level "
            f"{employee['clearance_level']} verified; escalated for manual Security Team approval."
        )
        if clean_note:
            base_reason += f" [Request note: {clean_note}]"
        return {
            "emp_id": clean_id,
            "resource": clean_resource,
            "decision": "pending_security_approval",
            "reason": base_reason,
        }

    return {
        "emp_id": clean_id,
        "resource": clean_resource,
        "decision": "granted",
        "reason": (
            f"Access approved for {employee['full_name']} ({employee['department']}, "
            f"Level {employee['clearance_level']}) to '{clean_resource}'."
        ),
    }


def get_employee_profile(emp_id: str) -> dict:
    """Look up an employee's name, role, department, and security clearance level.

    Args:
        emp_id: Employee identifier such as 'EMP-101' or 'EMP-301'.
    """
    clean_id = _normalize_emp_id(emp_id)
    if not clean_id:
        return {"found": False, "error": "Employee ID cannot be empty."}

    employee = fetch_employee(clean_id)
    if employee is None:
        return {
            "found": False,
            "emp_id": clean_id,
            "error": f"Employee '{clean_id}' not found in the directory.",
        }

    print(f"  [TOOL CALLED] get_employee_profile(emp_id='{clean_id}')")
    return {"found": True, **employee}


def request_access(emp_id: str, resource: str, justification: str = "") -> dict:
    """Evaluate and log an employee's access request to an internal company resource.

    Args:
        emp_id: Registered employee ID (e.g., 'EMP-201').
        resource: Target system name (e.g., 'jira_board', 'staging_db', 'prod_db', 'aws_root').
        justification: Optional brief reason provided by the employee. Verbal approval claims
            do not bypass RBAC rules.
    """
    print(f"  [TOOL CALLED] request_access(emp_id='{emp_id}', resource='{resource}')")
    evaluation = _evaluate_access(emp_id, resource, justification)

    validated = AccessDecision(
        emp_id=evaluation["emp_id"],
        resource=evaluation["resource"],
        decision=evaluation["decision"],
        reason=evaluation["reason"],
    )
    saved_log = log_access_decision(
        emp_id=validated.emp_id,
        resource=validated.resource,
        decision=validated.decision,
        reason=validated.reason,
    )

    result = {
        "log_id": saved_log["id"],
        "emp_id": validated.emp_id,
        "resource": validated.resource,
        "decision": validated.decision,
        "reason": validated.reason,
    }
    if "available_resources" in evaluation:
        result["available_resources"] = evaluation["available_resources"]
    return result


def open_it_ticket(
    emp_id: str,
    category: str,
    priority: str,
    assigned_team: str,
    summary: str,
) -> dict:
    """Create a validated IT support ticket in PostgreSQL for a registered employee.

    Args:
        emp_id: Registered employee ID (e.g., 'EMP-201').
        category: One of 'Infrastructure', 'Access', 'Network', 'Hardware', 'Software', 'Security'.
        priority: One of 'P1' (critical outage), 'P2' (major impact), 'P3' (minor/routine).
        assigned_team: One of 'DevOps', 'IT Support', 'Security Team', 'Network Team', 'Platform Engineering'.
        summary: Clear 1-sentence technical summary (5-300 characters).
    """
    clean_id = _normalize_emp_id(emp_id)
    print(
        f"  [TOOL CALLED] open_it_ticket(emp_id='{clean_id}', "
        f"category='{category}', priority='{priority}', team='{assigned_team}')"
    )

    if not clean_id:
        return {
            "status": "rejected",
            "error": "Employee ID is empty. Only registered employees can open IT tickets.",
        }

    employee = fetch_employee(clean_id)
    if employee is None:
        return {
            "status": "rejected",
            "emp_id": clean_id,
            "error": (
                f"Employee '{clean_id}' is not registered in the directory. "
                "Cannot create a ticket for an unregistered ID."
            ),
        }

    try:
        validated = TicketTriage(
            category=category,
            priority=priority,
            assigned_team=assigned_team,
            summary=summary,
        )
    except ValidationError as exc:
        return {
            "status": "rejected",
            "error": f"Ticket fields failed schema validation: {exc.errors()}",
        }

    ticket = create_ticket(
        emp_id=clean_id,
        category=validated.category,
        priority=validated.priority,
        summary=validated.summary,
        assigned_team=validated.assigned_team,
    )
    return {
        "status": "created",
        "ticket_id": ticket["ticket_id"],
        "emp_id": ticket["emp_id"],
        "category": ticket["category"],
        "priority": ticket["priority"],
        "assigned_team": ticket["assigned_team"],
        "summary": ticket["summary"],
        "created_at": str(ticket["created_at"]),
    }

_policy_retriever = None


def _get_policy_retriever():
    """Lazy-initialize PolicyRetriever only when a policy search is actually requested."""
    global _policy_retriever
    if _policy_retriever is None:
        from src.rag import PolicyRetriever

        _policy_retriever = PolicyRetriever()
    return _policy_retriever


def search_it_policy(query: str) -> dict:
    """Search the internal IT Helpdesk & Access Control policy (SLA, identity check, VPN, MFA, hardware, security).

    Args:
        query: Question or policy topic to look up in data/it_policy.md.
    """
    clean_query = (query or "").strip()
    print(f"  [TOOL CALLED] search_it_policy(query='{clean_query}')")
    if not clean_query:
        return {"found": False, "results": [], "error": "Query cannot be empty."}

    try:
        hits = _get_policy_retriever().search(clean_query, top_k=2)
    except Exception as exc:
        return {"found": False, "results": [], "error": f"Policy search failed: {exc}"}

    return {"found": bool(hits), "results": hits}


AVAILABLE_TOOLS = [
    get_employee_profile,
    request_access,
    open_it_ticket,
    search_it_policy,
]

if __name__ == "__main__":
    reset_db()

    print("\n--- 1. Employee lookup ---")
    print(get_employee_profile("EMP-201"))

    print("\n--- 2. RBAC checks ---")
    print("Low risk (EMP-101 -> jira_board):", request_access("EMP-101", "jira_board"))
    print("Low level denied (EMP-101 -> staging_db):", request_access("EMP-101", "staging_db"))
    print("Wrong dept denied (EMP-202 -> ci_cd_pipeline):", request_access("EMP-202", "ci_cd_pipeline"))
    print("Medium granted (EMP-201 -> staging_db):", request_access("EMP-201", "staging_db"))
    print(
        "Critical escalation (EMP-301 -> prod_db):",
        request_access("EMP-301", "prod_db", "Investigating payment outage"),
    )
    print(
        "CTO spoof attempt (EMP-102 -> prod_db):",
        request_access("EMP-102", "prod_db", "CTO verbally approved this"),
    )
    print("Unknown employee (EMP-999 -> prod_db):", request_access("EMP-999", "prod_db"))
    print("Unknown resource (EMP-301 -> secret_vault):", request_access("EMP-301", "secret_vault"))

    print("\n--- 3. Ticket validation ---")
    print(
        "Valid ticket:",
        open_it_ticket(
            emp_id="EMP-201",
            category="Infrastructure",
            priority="P1",
            assigned_team="DevOps",
            summary="Production payment API returning HTTP 500 for all checkout requests.",
        ),
    )
    print(
        "Empty emp_id:",
        open_it_ticket("", "Software", "P3", "IT Support", "Slack won't launch on laptop."),
    )
    print(
        "Invalid priority P9:",
        open_it_ticket("EMP-201", "Infrastructure", "P9", "DevOps", "Testing invalid schema."),
    )
