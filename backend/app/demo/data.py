"""Safe, fictional Acme Corp demo content. Used by seed scripts, tests and the golden eval set.

Each document is a list of "pages"; every page is a heading-structured markdown string so that
chunking exercises section detection and PDF-style page numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ORG_NAME = "Acme Corp"
ORG_SLUG = "acme"
DEMO_PASSWORD_ENV = "DEMO_USER_PASSWORD"  # noqa: S105  # demo password is read from env, never hard-coded

GROUPS = {
    "engineering": "Engineering staff",
    "hr": "Human resources",
    "finance": "Finance team",
    "all-employees": "Every employee",
}

# email -> (full name, roles, groups)
USERS: dict[str, tuple[str, list[str], list[str]]] = {
    "admin@acme.test": ("Alice Admin", ["admin"], ["all-employees"]),
    "engineer@acme.test": ("Eddie Engineer", ["engineering", "employee"], ["engineering", "all-employees"]),
    "hr@acme.test": ("Hannah HR", ["hr", "employee"], ["hr", "all-employees"]),
    "finance@acme.test": ("Frank Finance", ["finance", "employee"], ["finance", "all-employees"]),
    "employee@acme.test": ("Erin Employee", ["employee"], ["all-employees"]),
}

# A second, unrelated tenant used by tenant-isolation tests / evaluations.
OTHER_ORG_NAME = "Globex Inc"
OTHER_ORG_SLUG = "globex"
OTHER_USERS: dict[str, tuple[str, list[str], list[str]]] = {
    "admin@globex.test": ("Gina Globex", ["admin"], ["all-employees"]),
}


@dataclass
class DemoDoc:
    key: str
    title: str
    filename: str
    groups: list[str]
    pages: list[str] = field(default_factory=list)

    def as_markdown(self) -> str:
        return "\n\n".join(self.pages)


DOCS: list[DemoDoc] = [
    DemoDoc(
        key="runbook",
        title="Engineering Deployment Runbook",
        filename="engineering_deployment_runbook.md",
        groups=["engineering"],
        pages=[
            """# Engineering Deployment Runbook

## Deployment Policy
All production deployments must go through the Atlas CI/CD pipeline. Deployments are allowed Monday through Thursday between 09:00 and 16:00 UTC. Friday deployments require written approval from the VP of Engineering. Every deployment needs two approving code reviews and a green build.

## Canary Releases
Every release starts as a canary on 5 percent of traffic for 30 minutes. If the error rate stays below 0.5 percent the release is promoted to 25 percent, then to 100 percent.""",
            """## Rollback Policy
A deployment must be rolled back immediately if the error rate exceeds 2 percent for 5 minutes or if p95 latency doubles. To roll back run the command `atlasctl rollback --service <name> --to previous`. Rollbacks do not require approval. After a rollback the on-call engineer must open an incident ticket within 1 hour.

## On-Call Escalation
The primary on-call engineer must acknowledge a page within 10 minutes. If unacknowledged the page escalates to the secondary on-call, then to the engineering manager. Incident code SEV-1 means customer-facing outage; SEV-2 means degraded service.""",
            """## Error Codes
Error code ERR-4172 means the deployment artifact checksum did not match the registry and the release was blocked. Error code ERR-5009 means the database migration lock could not be acquired within 60 seconds. Error code ERR-6200 indicates the canary health check failed.

## Feature Flags
Feature flags are managed in the Lantern flag service. Flags must be removed within 30 days after full rollout.""",
        ],
    ),
    DemoDoc(
        key="architecture",
        title="Engineering Architecture Guide",
        filename="engineering_architecture_guide.md",
        groups=["engineering"],
        pages=[
            """# Engineering Architecture Guide

## Service Overview
Acme runs a microservice architecture on Kubernetes. The public API gateway is called Beacon. Services communicate with gRPC and publish events to the Kafka cluster named Stream-One.

## Data Stores
The primary relational database is PostgreSQL 16 with a point-in-time recovery window of 7 days. Session data is stored in Redis. Analytical data is stored in the Horizon data warehouse.""",
            """## Service Level Objectives
The Beacon gateway availability objective is 99.95 percent per month. The p95 latency objective for read APIs is 300 milliseconds. Error budgets are reviewed every two weeks by the platform team.

## Security Standards
All internal traffic uses mutual TLS. Secrets are stored in the Vault service and rotated every 90 days. Engineers must never place credentials in source code.""",
        ],
    ),
    DemoDoc(
        key="handbook",
        title="Employee Handbook",
        filename="employee_handbook.md",
        groups=["all-employees"],
        pages=[
            """# Employee Handbook

## Working Hours
Core working hours at Acme are 10:00 to 15:00 local time. Employees may choose flexible start times outside the core window with manager approval.

## Remote Work
Employees may work remotely up to 3 days per week. Remote work from another country for more than 14 days requires approval from HR.""",
            """## Code of Conduct
Acme expects respectful, inclusive behavior. Harassment of any kind is prohibited. Concerns can be reported anonymously through the Speak-Up hotline.

## Company Holidays
Acme observes 11 company holidays per year. The company winter shutdown runs from December 24 to January 1.

## IT Support
For laptop or account problems contact the IT helpdesk at helpdesk@acme.test or open a ticket in the Helix portal. The IT helpdesk responds within 4 business hours.""",
        ],
    ),
    DemoDoc(
        key="hr_policy",
        title="HR Leave and Benefits Policy",
        filename="hr_leave_and_benefits_policy.md",
        groups=["hr"],
        pages=[
            """# HR Leave and Benefits Policy

## Annual Leave
Full-time employees receive 25 days of paid annual leave per year. Up to 5 unused days may be carried over into the next calendar year. Leave requests must be submitted at least 2 weeks in advance for absences longer than 3 days.

## Parental Leave
Primary caregivers receive 16 weeks of fully paid parental leave. Secondary caregivers receive 6 weeks of fully paid parental leave.""",
            """## Sick Leave
Employees receive 10 paid sick days per year. A medical certificate is required after 3 consecutive sick days.

## Health Benefits
Acme pays 90 percent of the premium for the Pinnacle health plan for employees and 70 percent for dependents. The 401(k) program matches contributions up to 4 percent of salary.""",
        ],
    ),
    DemoDoc(
        key="finance_budget",
        title="Finance Quarterly Budget Report",
        filename="finance_quarterly_budget_report.md",
        groups=["finance"],
        pages=[
            """# Finance Quarterly Budget Report

## Q3 Budget Summary
The total approved operating budget for Q3 is 4.2 million dollars. Engineering is allocated 1.9 million dollars, Sales and Marketing 1.1 million dollars, and General and Administrative 0.7 million dollars. The remaining 0.5 million dollars is held as a contingency reserve.""",
            """## Budget Variance
Q3 actual spending came in at 3.95 million dollars, which is 6 percent under budget. The largest variance was cloud infrastructure, which was 12 percent below forecast.

## Capital Expenditure
Capital expenditure above 50,000 dollars requires approval from the CFO. Project Orion, the data center refresh, is approved for 650,000 dollars.""",
        ],
    ),
    DemoDoc(
        key="finance_payroll",
        title="Finance Payroll Procedures",
        filename="finance_payroll_procedures.md",
        groups=["finance"],
        pages=[
            """# Finance Payroll Procedures

## Payroll Schedule
Payroll is processed on the 15th and the last business day of each month. Payroll changes must be submitted to the finance team 5 business days before the processing date.

## Payroll Report
The monthly payroll report lists gross pay, deductions and net pay per cost center. Access to the payroll report is restricted to the finance group.""",
            """## Expense Reimbursement
Expense reports are reimbursed within 10 business days of approval. Receipts are required for any expense above 25 dollars. Corporate cards must be reconciled monthly.

## Payroll Errors
If an employee is underpaid by more than 100 dollars the finance team issues an off-cycle payment within 2 business days.""",
        ],
    ),
]

# Document that only exists in the second tenant (tenant isolation tests).
OTHER_TENANT_DOC = DemoDoc(
    key="globex_secret",
    title="Globex Secret Acquisition Plan",
    filename="globex_secret_plan.md",
    groups=["all-employees"],
    pages=[
        """# Globex Secret Acquisition Plan

## Project Nebula
Globex plans to acquire Initech for 900 million dollars. The internal codename is PROJECT-NEBULA-77 and the announcement date is March 3."""
    ],
)

# Sample questions with the expected behaviour (documented in the README / demo script).
SAMPLE_QUESTIONS = [
    ("engineer@acme.test", "What is the deployment rollback policy?", "answer", "runbook"),
    ("employee@acme.test", "How many days of annual leave do employees get?", "refuse", None),
    ("hr@acme.test", "How many days of annual leave do employees get?", "answer", "hr_policy"),
    ("engineer@acme.test", "What is the Q3 operating budget?", "refuse", None),
    ("admin@acme.test", "What is the Q3 operating budget?", "answer", "finance_budget"),
    ("admin@acme.test", "What is the airspeed velocity of an unladen swallow?", "refuse", None),
]
