import uuid

from app.core.authz import Principal
from app.core.kv import MemoryStore, SafeStore
from app.services.cache_service import CacheService, answer_cache_key, normalize_for_cache

ORG, ORG2 = uuid.uuid4(), uuid.uuid4()
G1, G2 = uuid.uuid4(), uuid.uuid4()


def principal(org=ORG, user=None, groups=(G1,), admin=False):
    return Principal(
        user_id=user or uuid.uuid4(),
        organization_id=org,
        email="x@y.test",
        full_name="x",
        role_ids=frozenset({1} if admin else {6}),
        group_ids=frozenset(groups),
    )


def test_same_inputs_same_key_and_question_normalized():
    p = principal(user=uuid.UUID(int=1))
    assert answer_cache_key(p, "What is X?") == answer_cache_key(p, "  what   is X?  ")
    assert normalize_for_cache("  Héllo   World ") == "héllo world"


def test_key_differs_per_user_even_with_identical_groups():
    a, b = principal(), principal()
    assert answer_cache_key(a, "q") != answer_cache_key(b, "q")


def test_key_differs_per_tenant_and_permission_set():
    uid = uuid.uuid4()
    base = answer_cache_key(principal(user=uid), "q")
    assert base != answer_cache_key(principal(org=ORG2, user=uid), "q")
    assert base != answer_cache_key(principal(user=uid, groups=(G1, G2)), "q")
    assert base != answer_cache_key(principal(user=uid, admin=True), "q")


def test_key_includes_retrieval_prompt_model_and_epoch():
    p = principal(user=uuid.UUID(int=5))
    base = answer_cache_key(p, "q")
    assert base != answer_cache_key(p, "q", retrieval_config_version="ret-v2")
    assert base != answer_cache_key(p, "q", prompt_version="answer-v2")
    assert base != answer_cache_key(p, "q", model="other-model")
    assert base != answer_cache_key(p, "q", epoch="1")
    assert str(ORG) in base  # tenant-prefixed for easy per-tenant purging


def test_epoch_bump_invalidates_previous_keys():
    cache = CacheService(SafeStore(MemoryStore()))
    p = principal(user=uuid.UUID(int=7))
    k1 = cache.key_for(p, "q")
    cache.put(k1, {"answer": "cached"})
    assert cache.get(k1) == {"answer": "cached"}
    cache.bump_epoch(ORG)
    k2 = cache.key_for(p, "q")
    assert k1 != k2 and cache.get(k2) is None
