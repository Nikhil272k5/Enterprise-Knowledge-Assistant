import uuid

from sqlalchemy.dialects import postgresql

from app.core.authz import Principal, get_authorized_chunk_filters, get_authorized_document_filters
from app.core.constants import ADMIN_ROLE_ID

ORG = uuid.uuid4()
USER = uuid.uuid4()
G1, G2 = uuid.uuid4(), uuid.uuid4()


def sql(expr) -> str:
    return str(expr.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_filter_always_scopes_to_organization():
    s = sql(get_authorized_chunk_filters(ORG, USER, {6}, {G1}))
    assert f"document_chunks.organization_id = '{ORG}'" in s
    assert f"documents_1.organization_id = '{ORG}'" in s


def test_regular_user_filter_checks_public_or_group_membership():
    s = sql(get_authorized_chunk_filters(ORG, USER, {6}, {G1, G2}))
    assert "visibility = 'public'" in s
    assert "document_group_permissions" in s
    assert str(G1) in s and str(G2) in s


def test_only_ready_documents_are_authorized():
    assert "status = 'ready'" in sql(get_authorized_chunk_filters(ORG, USER, {6}, {G1}))


def test_admin_filter_has_no_group_clause_but_keeps_tenant():
    s = sql(get_authorized_chunk_filters(ORG, USER, {ADMIN_ROLE_ID}, set()))
    assert "document_group_permissions" not in s
    assert f"organization_id = '{ORG}'" in s


def test_user_without_groups_gets_only_public_docs():
    s = sql(get_authorized_chunk_filters(ORG, USER, {6}, set()))
    assert "visibility = 'public'" in s
    assert "document_group_permissions" not in s


def test_document_filter_mirrors_chunk_filter():
    s = sql(get_authorized_document_filters(ORG, USER, {6}, {G1}))
    assert f"documents.organization_id = '{ORG}'" in s and "visibility = 'public'" in s
    unready = sql(get_authorized_document_filters(ORG, USER, {6}, {G1}, include_unready=True))
    assert "status = 'ready'" not in unready


def test_principal_permission_hash_changes_with_groups_and_admin():
    base = dict(user_id=USER, organization_id=ORG, email="a@b.test", full_name="A")
    p1 = Principal(**base, role_ids=frozenset({6}), group_ids=frozenset({G1}))
    p2 = Principal(**base, role_ids=frozenset({6}), group_ids=frozenset({G1, G2}))
    p3 = Principal(**base, role_ids=frozenset({ADMIN_ROLE_ID}), group_ids=frozenset({G1}))
    p4 = Principal(**{**base, "organization_id": uuid.uuid4()}, role_ids=frozenset({6}), group_ids=frozenset({G1}))
    assert len({p1.permission_hash, p2.permission_hash, p3.permission_hash, p4.permission_hash}) == 4
    assert p1.permission_hash == Principal(**base, role_ids=frozenset({6}), group_ids=frozenset({G1})).permission_hash
