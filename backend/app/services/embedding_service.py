"""Embeddings: OpenAI -> sentence-transformers -> deterministic local hashing fallback.

The local fallback ("local-hash-v1") is a signed feature-hashing bag-of-stems model with bigrams.
It needs no downloads, is deterministic (CI friendly) and gives genuinely useful lexical-semantic
similarity, so the app runs end to end with no API keys.
"""

from __future__ import annotations

import hashlib
import logging
import math
from functools import lru_cache

import httpx
import numpy as np

from app.core.config import get_settings
from app.core.exceptions import ProviderError
from app.core.kv import SafeStore, get_store
from app.core.logging import log_event
from app.core.resilience import CircuitBreaker, retry_call
from app.core.text_utils import content_hash, tokenize

logger = logging.getLogger(__name__)
_openai_breaker = CircuitBreaker("openai-embeddings")
EMBED_CACHE_TTL = 7 * 24 * 3600


def _hash_embed(text: str, dim: int) -> list[float]:
    vec = np.zeros(dim, dtype=np.float64)
    tokens = tokenize(text)
    grams = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
    for g in grams:
        h = hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] & 1 else -1.0
        weight = 1.0 if "_" not in g else 0.6
        vec[idx] += sign * weight
    norm = float(np.linalg.norm(vec))
    return (vec / norm).tolist() if norm else vec.tolist()


@lru_cache(maxsize=1)
def _st_model(name: str):  # pragma: no cover - needs optional heavy dependency
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(name)


class EmbeddingService:
    def __init__(self, store: SafeStore | None = None) -> None:
        self.settings = get_settings()
        self._store = store

    @property
    def store(self) -> SafeStore:
        return self._store or get_store()

    @property
    def dim(self) -> int:
        return self.settings.embedding_dim

    @property
    def provider(self) -> str:
        p = self.settings.resolved_embedding_provider
        if p == "sentence_transformers" and not _has_sentence_transformers():
            return "local"
        return p

    @property
    def model_name(self) -> str:
        s = self.settings
        if self.provider == "openai":
            return f"{s.default_embedding_model}@{s.embedding_dim}"
        if self.provider == "sentence_transformers":
            return s.local_embedding_model
        return f"local-hash-v1@{s.embedding_dim}"

    # ------------------------------------------------------------------ public API
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Batch embed with a content-hash cache (key includes the model, so no cross-model mixes)."""
        out: list[list[float] | None] = [None] * len(texts)
        keys = [f"emb:{self.model_name}:{content_hash(t)}" for t in texts]
        missing: list[int] = []
        for i, k in enumerate(keys):
            cached = self.store.get_json(k)
            if isinstance(cached, list) and len(cached) == self.dim:
                out[i] = cached
            else:
                missing.append(i)
        bs = self.settings.embedding_batch_size
        for start in range(0, len(missing), bs):
            idxs = missing[start : start + bs]
            vectors = self._embed_uncached([texts[i] for i in idxs])
            for i, v in zip(idxs, vectors, strict=True):
                out[i] = v
                self.store.set_json(keys[i], v, EMBED_CACHE_TTL)
        return [v for v in out if v is not None]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    # ------------------------------------------------------------------ providers
    def _embed_uncached(self, texts: list[str]) -> list[list[float]]:
        provider = self.provider
        if provider == "openai":
            try:
                return retry_call(
                    lambda: _openai_breaker.call(lambda: self._openai(texts)),
                    retries=self.settings.provider_max_retries,
                    base_delay=self.settings.provider_backoff_base_seconds,
                    op="embeddings",
                )
            except ProviderError as exc:
                # Falling back would silently mix vector spaces in one index -> fail loudly.
                log_event(logger, "embedding_failed", level=logging.ERROR, category=exc.category)
                raise
        if provider == "sentence_transformers":
            model = _st_model(self.settings.local_embedding_model)  # pragma: no cover
            vecs = model.encode(texts, normalize_embeddings=True)  # pragma: no cover
            return [_fit(v.tolist(), self.dim) for v in vecs]  # pragma: no cover
        return [_hash_embed(t, self.dim) for t in texts]

    def _openai(self, texts: list[str]) -> list[list[float]]:
        s = self.settings
        try:
            resp = httpx.post(
                f"{s.openai_base_url.rstrip('/')}/embeddings",
                headers={"Authorization": f"Bearer {s.openai_api_key}"},
                json={"model": s.default_embedding_model, "input": texts, "dimensions": self.dim},
                timeout=s.embedding_timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderError("embedding timeout", transient=True, category="timeout") from exc
        if resp.status_code == 429 or resp.status_code >= 500:
            raise ProviderError("embedding unavailable", transient=True, category="provider_5xx")
        if resp.status_code >= 400:
            raise ProviderError("embedding rejected", transient=False, category="provider_4xx")
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        return [_fit(d["embedding"], self.dim) for d in data]


def _fit(vec: list[float], dim: int) -> list[float]:
    v = vec[:dim] + [0.0] * max(0, dim - len(vec))
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v] if norm else v


def _has_sentence_transformers() -> bool:
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        return False
    return True


def cosine(a: list[float], b: list[float]) -> float:
    return float(np.dot(np.asarray(a), np.asarray(b)))
