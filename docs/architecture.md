# Architecture

## Components

```mermaid
flowchart LR
  UI[React + Vite UI<br/>nginx, non-root] -- "/api (same origin)" --> API[FastAPI]
  API --> PG[(PostgreSQL 16<br/>pgvector + FTS + RLS)]
  API --> R[(Redis<br/>cache + rate limits)]
  API -. optional .-> LLM[OpenAI / Anthropic]
  API -. optional .-> CO[Cohere Rerank]
  API -. optional .-> LF[Langfuse]
  W[Ingestion worker<br/>BackgroundTasks or poller] --> PG
```

All state lives in PostgreSQL (users, documents, chunks, embeddings, audit, metrics, evaluation runs) and Redis
(response cache, rate-limit counters, per-tenant ACL epoch). The API is stateless and horizontally scalable.
Redis is optional: without `REDIS_URL` an in-process store is used (single replica only).

## A. Request flow

```mermaid
sequenceDiagram
  participant U as User
  participant A as FastAPI
  participant Z as Authz filter (SQL)
  participant R as Retrieval
  participant L as LLM
  U->>A: POST /chat/query/stream (JWT)
  A->>A: validate JWT, load roles + groups, rate limit
  A->>A: normalize + injection check, cache lookup (org+user+perm hash+epoch)
  A->>R: embed query
  R->>Z: vector search (pgvector) with authorization WHERE
  R->>Z: keyword search (tsvector) with the SAME authorization WHERE
  R->>R: RRF fusion (k=60)
  R->>R: rerank (Cohere, cross-encoder, else RRF order) + 0..1 confidence
  alt best confidence < threshold (0.30)
    A-->>U: refusal (no LLM call)
  else enough evidence
    R->>L: authorized chunks only, as delimited untrusted data
    L-->>A: JSON {answer, citations[], refused, confidence}
    A->>A: validate JSON, rebuild citations from authorized chunks
    A-->>U: SSE events + completed payload
  end
  A->>A: audit log, query metrics, trace row
```

Event order on the stream: `retrieval_started` -> `sources_ready` -> `token`* -> `completed` (or `error`).
`sources_ready` is emitted only after the answer is validated, so a rejected answer never leaks its sources.

## B. Ingestion flow

```mermaid
flowchart LR
  Up[Upload<br/>admin only] --> V[Validate: size, extension,<br/>MIME, magic bytes, UTF-8]
  V --> S[(Storage: tenant-scoped path)]
  V --> D[documents row = pending<br/>+ group permissions]
  D --> X[Extract text<br/>PDF pages / DOCX headings / TXT / MD]
  X --> C[Chunk ~500 tokens, 75 overlap,<br/>heading-aware]
  C --> E[Embed batch]
  E --> I[(document_chunks:<br/>vector + tsvector + metadata)]
  I --> Ready[status = ready<br/>bump tenant ACL epoch]
```

Ingestion is idempotent per tenant + SHA-256 checksum (duplicate upload -> 409) and re-runnable: chunks are replaced in
one transaction. Failures set `status = failed` with a short, non-sensitive reason; details stay in server logs.

## C. Security flow

```mermaid
flowchart LR
  T[JWT] --> O[Organization]
  O --> RG[Roles + groups<br/>loaded from DB, not from the token]
  RG --> F[get_authorized_chunk_filters<br/>in SQL at retrieval time]
  F --> RLS[Postgres Row Level Security<br/>defense in depth]
  RLS --> Ch[Authorized chunks only]
  Ch --> Ans[Answer + citations<br/>rebuilt server-side]
  Ans --> Au[Audit log + metrics<br/>ids and hashes, no restricted text]
```

Details and the threat model are in [security.md](security.md).

## Retrieval configuration

| Setting | Default | Notes |
|---|---|---|
| chunk size / overlap | 500 / 75 tokens | heading-aware, page numbers kept for PDFs |
| vector top-k / keyword top-k | 20 / 20 | both filtered by the same authorization predicate |
| RRF `k` | 60 | `score = sum(1 / (k + rank))` |
| rerank top-n / final top-k | 20 / 5 | max 3 chunks per document, 3000-token context cap |
| evidence threshold | 0.30 | on a 0..1 confidence, regardless of which reranker ran |
| embeddings | OpenAI -> sentence-transformers -> `local-hash-v1` (384-d, offline) | |
| LLM | OpenAI/Anthropic -> deterministic extractive fallback | |

## Reliability

- Timeouts on every provider call; retries only for transient errors with exponential backoff and jitter.
- Circuit breaker around Cohere. Reranker failure falls back to RRF order.
- LLM failure with strong evidence returns the sources and a safe message (`degraded: true`), never a 500.
- Redis outage degrades to cache misses and a fail-open limiter instead of failing requests.
- `/health` is liveness only; `/ready` checks Postgres, pgvector and Redis and exposes no details.

## Observability

Structured JSON logs (request id, no secrets or restricted text) and a `query_metrics` row per question
(latencies by stage, tokens, cost, cache hit, refusal, error category, model/prompt/retrieval versions, a JSON trace).
Langfuse is optional and additive. The Metrics page aggregates p50/p95/p99, cost per query, cache hit rate, refusal and
error rates, and the latest evaluation score, with alert thresholds configurable via environment variables.