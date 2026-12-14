"""Application configuration (12-factor, environment driven). No secrets live in code."""

from __future__ import annotations

import secrets
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EMBEDDING_DIM = 384  # fixed pgvector column width; OpenAI models are asked for 384 dims


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = "development"
    database_url: str = ""  # runtime role (non-superuser so RLS applies)
    migration_database_url: str = ""  # owner/admin role for Alembic; defaults to DATABASE_URL
    redis_url: str = ""

    # auth
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    allow_public_registration: bool = True
    cors_origins: str = "http://localhost:5173"
    trust_proxy_headers: bool = False

    # providers
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str = ""
    cohere_api_key: str = ""
    embedding_provider: str = "auto"  # auto | openai | sentence_transformers | local
    llm_provider: str = "auto"  # auto | openai | anthropic | fake
    default_llm_model: str = "gpt-4o-mini"
    default_embedding_model: str = "text-embedding-3-small"
    local_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    cross_encoder_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    cohere_rerank_model: str = "rerank-v3.5"
    embedding_dim: int = EMBEDDING_DIM

    # observability
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    # storage / ingestion
    storage_path: str = "./storage"
    max_upload_mb: int = 25
    ingestion_mode: str = "background"  # background | worker
    chunk_size_tokens: int = 500
    chunk_overlap_tokens: int = 75
    chunking_config_version: str = "chunk-v1"
    embedding_batch_size: int = 64

    # rate limits / cache
    rate_limit_chat_per_minute: int = 30
    rate_limit_upload_per_hour: int = 10
    rate_limit_ip_per_minute: int = 120
    rate_limit_auth_per_minute: int = 20
    cache_ttl_seconds: int = 900

    # retrieval
    retrieval_score_threshold: float = 0.30
    reranker_enabled: bool = True
    retrieval_config_version: str = "ret-v1"
    prompt_version: str = "answer-v1"
    vector_top_k: int = 20
    keyword_top_k: int = 20
    rrf_k: int = 60
    rerank_top_n: int = 20
    final_top_k: int = 5
    context_token_limit: int = 3000
    max_chunks_per_document: int = 3
    max_question_chars: int = 2000

    # reliability
    llm_timeout_seconds: float = 30.0
    rerank_timeout_seconds: float = 8.0
    embedding_timeout_seconds: float = 15.0
    provider_max_retries: int = 3
    provider_backoff_base_seconds: float = 0.5

    # alert thresholds
    alert_p95_latency_ms: float = 5000.0
    alert_error_rate: float = 0.05
    alert_cost_per_query_usd: float = 0.05
    alert_min_eval_score: float = 0.70
    eval_regression_threshold: float = 0.05

    expose_cache_flag_to_all: bool = Field(default=False)

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        if not self.jwt_secret_key:
            if self.app_env == "production":
                raise ValueError("JWT_SECRET_KEY must be set in production")
            # ephemeral per-process key: tokens are invalidated on restart (dev/test only)
            self.jwt_secret_key = secrets.token_urlsafe(48)
        if self.app_env == "production" and len(self.jwt_secret_key) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters in production")
        if self.jwt_algorithm not in {"HS256", "HS384", "HS512"}:
            raise ValueError("JWT_ALGORITHM must be an HMAC algorithm")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_llm_provider(self) -> str:
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.openai_api_key:
            return "openai"
        if self.anthropic_api_key:
            return "anthropic"
        return "fake"

    @property
    def resolved_embedding_provider(self) -> str:
        if self.embedding_provider != "auto":
            return self.embedding_provider
        return "openai" if self.openai_api_key else "local"

    @property
    def resolved_llm_model(self) -> str:
        if self.resolved_llm_provider == "fake":
            return "fake-extractive-v1"
        if self.resolved_llm_provider == "anthropic" and self.default_llm_model.startswith("gpt"):
            return "claude-3-5-haiku-latest"
        return self.default_llm_model

    @property
    def resolved_embedding_model(self) -> str:
        provider = self.resolved_embedding_provider
        if provider == "openai":
            return f"{self.default_embedding_model}@{self.embedding_dim}"
        if provider == "sentence_transformers":
            return self.local_embedding_model
        return f"local-hash-v1@{self.embedding_dim}"

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
