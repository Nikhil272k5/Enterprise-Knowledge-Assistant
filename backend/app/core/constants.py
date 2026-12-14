"""Well-known identifiers shared by migrations, services and tests."""

ROLE_NAMES: list[tuple[int, str, str]] = [
    (1, "admin", "Organization administrator: access to every document in the tenant"),
    (2, "hr", "Human resources"),
    (3, "engineering", "Engineering"),
    (4, "finance", "Finance"),
    (5, "sales", "Sales"),
    (6, "employee", "Regular employee"),
]
ROLE_ID_BY_NAME = {name: rid for rid, name, _ in ROLE_NAMES}
ADMIN_ROLE_ID = ROLE_ID_BY_NAME["admin"]

REFUSAL_MESSAGE = "I don't know based on the available authorized documents."
SAFE_ERROR_MESSAGE = "The assistant could not complete this request. Please try again later."

DOC_STATUS_PENDING = "pending"
DOC_STATUS_PROCESSING = "processing"
DOC_STATUS_READY = "ready"
DOC_STATUS_FAILED = "failed"

DECISION_ALLOWED = "allowed"
DECISION_REFUSED = "refused"
DECISION_BLOCKED = "blocked"
DECISION_ERROR = "error"
