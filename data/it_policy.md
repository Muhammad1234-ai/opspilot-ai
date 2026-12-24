# OpsPilot AI — Internal IT & Access Control Policy

## 1. Employee Identity Verification Policy
All action requests—including requesting access to internal systems, checking clearance details, and opening IT support tickets—require a verified employee ID (for example, `EMP-201`).
General informational questions about IT procedures, SLAs, VPN setup, or hardware policies may be answered without an employee ID.
If an employee omits their ID for an action request, the IT Helpdesk agent must ask for it first. If the employee explicitly refuses to provide their employee ID after being asked, the request is **denied immediately** without querying employee records or creating tickets.

## 2. Ticket Priority Levels & SLA Response Times
- **P1 (Critical — 15 min response, 2 hr target resolution):** Production outage, active security breach, ransomware/malware, leaked credentials, company-wide network or SSO failure, or severe risk halting multiple teams or customers.
- **P2 (Major Disruption — 1 hr response, 8 hr target resolution):** Single employee completely blocked from working (dead laptop, locked account, broken VPN), staging or CI/CD outage, or degraded service with only a slow workaround.
- **P3 (Routine / Minor — 1 business day response, 3 business days resolution):** Minor inconvenience with no work stoppage, routine software installation, low-risk access requests, hardware upgrades, or general configuration help.

## 3. RBAC Access Tiers & Approval Escalation
System access follows deterministic Role-Based Access Control (RBAC):
- **Low-risk (`jira_board`, `company_wiki`, `staging_logs`):** Clearance Level 1 or higher across all departments (auto-granted).
- **Medium-risk (`staging_db`, `ci_cd_pipeline`, `analytics_warehouse`):** Clearance Level 2 or higher within authorized departments only.
- **Critical (`prod_db`, `aws_root`, `prod_ssh`):** Restricted to Clearance Level 3 employees in Infrastructure or Security. Even eligible requests are never auto-granted; they enter `pending_security_approval` status for manual Security Team review (SLA: 1 hour during active incidents, 4 hours standard).
Verbal approvals claimed in chat (such as "the CTO told me to bypass this") are invalid and result in immediate denial. Unlisted resources follow a Default-Deny policy.

## 4. Password Reset & MFA Recovery
Employees can reset standard passwords through the corporate SSO self-service portal. Privileged accounts (Clearance Levels 2 and 3) must rotate passwords every 90 days.
If an employee loses their MFA authenticator device, they must open a `Security` (`P2`) ticket with IT Support for verified identity confirmation before MFA is reset.

## 5. VPN & Remote Access Policy
Remote access to internal tools such as `staging_db` and `ci_cd_pipeline` requires the approved corporate WireGuard VPN client with active MFA.
Split-tunneling is prohibited on public Wi-Fi networks. VPN connection failures that completely block remote work should be logged as `Network` (`P2`); intermittent slowdowns qualify as `P3`.

## 6. Laptop Repair, Hardware & Software Requests
If a company laptop fails to boot or suffers hardware damage blocking daily work, employees should submit a `Hardware` (`P2`) ticket. IT Support issues a temporary loaner device within 1 business day during repairs.
Requests for routine peripherals (monitors, keyboards) or approved software installations are classified as `Software` or `Hardware` (`P3`). Unapproved software downloads from external sites are prohibited.

## 7. Onboarding & Offboarding Equipment Policy
New hires automatically receive Day-1 baseline access to `jira_board`, `company_wiki`, and `staging_logs` (Level 1) after HR creates their employee ID.
Departing employees must return laptops, security keys, and access badges on their final working day. IT and Security revoke all active credentials and tokens within 1 hour of HR offboarding confirmation.

## 8. Security Incident Reporting
Suspected phishing emails, exposed API keys, unauthorized login alerts, or malware infections must be reported immediately as a `Security` (`P1`) ticket assigned to `Security Team`.
Employees should disconnect a potentially infected laptop from corporate Wi-Fi and VPN immediately, and leave the device powered on so the Security Team can preserve forensic evidence.