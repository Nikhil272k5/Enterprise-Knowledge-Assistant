"""Permission-aware response cache keys, with a per-tenant ACL epoch for instant invalidation."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from app.core.authz import Principal
from app.core.config import get_settings
from app.core.kv import SafeStore, get_store

EPOCH_TTL = 30 * 24 * 3600


def normalize_for_cache(question: str) -> str:
    q = unicodedata.normalize("NFKC", question).strip().lower()
    return re.sub(r"\s+", " ", q)


def answer_cache_key(
    principal: Principal,
    question: str,
    *,
    retrieval_config_version: str | None = None,
    prompt_version: str | None = None,
    model: str | None = None,
    epoch: str = "0",
) -> str:
    """Key = org + user + permission/group hash + normalized question + retrieval cfg + prompt
    version + model + tenant ACL epoch.

    Including the user id AND the permission hash means two users (or one user after a group
    change) never share an entry, so a cached answer can never contain material the current
    requester may not read. The epoch changes whenever documents/permissions change.
    """
    s = get_settings()
    parts = [
        f"org={principal.organization_id}",
        f"user={principal.user_id}",
        f"perm={principal.permission_hash}",
        f"q={normalize_for_cache(question)}",
        f"ret={retrieval_config_version or s.retrieval_config_version}",
        f"prompt={prompt_version or s.prompt_version}",
        f"model={model or s.resolved_llm_model}",
        f"thr={s.retrieval_score_threshold}",
        f"epoch={epoch}",
    ]
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
    return f"ans:{principal.organization_id}:{digest}"


class CacheService:
    def __init__(self, store: SafeStore | None = None) -> None:
        self._store = store

    @property
    def store(self) -> SafeStore:
        return self._store or get_store()

    def epoch(self, organization_id) -> str:
        return self.store.get(f"epoch:{organization_id}") or "0"

    def bump_epoch(self, organization_id) -> None:
        """Invalidate every cached answer of a tenant (document added/removed/ACL changed)."""
        self.store.incr(f"epoch:{organization_id}", EPOCH_TTL)

    def key_for(self, principal: Principal, question: str) -> str:
        return answer_cache_key(principal, question, epoch=self.epoch(principal.organization_id))

    def get(self, key: str) -> dict | None:
        value = self.store.get_json(key)
        return value if isinstance(value, dict) else None

    def put(self, key: str, value: dict) -> None:
        self.store.set_json(key, value, get_settings().cache_ttl_seconds)

    def invalidate(self, key: str) -> None:
        self.store.delete(key)
