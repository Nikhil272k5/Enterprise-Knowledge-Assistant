"""Import every model so Base.metadata is complete (used by Alembic and tests)."""

from app.db.models.documents import Document, DocumentChunk, DocumentGroupPermission
from app.db.models.ops import (
    AuditLog,
    ChatMessage,
    ChatSession,
    EvaluationRun,
    QueryMetric,
)
from app.db.models.tenancy import (
    AccessGroup,
    Organization,
    RefreshToken,
    Role,
    User,
    UserGroup,
    UserRole,
)

__all__ = [
    "AccessGroup",
    "AuditLog",
    "ChatMessage",
    "ChatSession",
    "Document",
    "DocumentChunk",
    "DocumentGroupPermission",
    "EvaluationRun",
    "Organization",
    "QueryMetric",
    "RefreshToken",
    "Role",
    "User",
    "UserGroup",
    "UserRole",
]
