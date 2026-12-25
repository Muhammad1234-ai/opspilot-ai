from typing import Literal

from pydantic import BaseModel, Field

TicketCategory = Literal[
    "Infrastructure",
    "Access",
    "Network",
    "Hardware",
    "Software",
    "Security",
]

TicketPriority = Literal["P1", "P2", "P3"]

AssignedTeam = Literal[
    "DevOps",
    "IT Support",
    "Security Team",
    "Network Team",
    "Platform Engineering",
]

AccessDecisionType = Literal[
    "granted",
    "denied",
    "pending_security_approval",
]


class TicketTriage(BaseModel):
    """Structured schema for validated IT Helpdesk tickets."""

    category: TicketCategory = Field(
        ...,
        description=(
            "Issue category: Infrastructure, Access, Network, "
            "Hardware, Software, or Security."
        ),
    )
    priority: TicketPriority = Field(
        ...,
        description=(
            "Urgency level: P1 (production outage or critical blocker), "
            "P2 (major disruption), P3 (minor request or routine task)."
        ),
    )
    assigned_team: AssignedTeam = Field(
        ...,
        description=(
            "Responsible team: DevOps, IT Support, Security Team, "
            "Network Team, or Platform Engineering."
        ),
    )
    summary: str = Field(
        ...,
        min_length=5,
        max_length=300,
        description="Concise 1-sentence technical summary of the employee's issue.",
    )


class AccessDecision(BaseModel):
    """Structured representation of an RBAC access evaluation result."""

    emp_id: str
    resource: str
    decision: AccessDecisionType
    reason: str
