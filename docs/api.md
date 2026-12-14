# API reference

Interactive docs: `http://127.0.0.1:8000/docs` (OpenAPI at `/openapi.json`; disabled when `APP_ENV=production`).
All routes are under `/api/v1` except `/health` and `/ready`. Auth is `Authorization: Bearer <access_token>`.

Errors always have the shape `{"error": {"code": "...", "message": "...", "request_id": "..."}}`. Messages are generic;
stack traces, SQL and provider bodies never reach the client. Forbidden and non-existent resources both return `404`.

| Status | Meaning |
|---|---|
| 401 | missing/invalid/expired token or wrong credentials (same message for unknown user and wrong password) |
| 403 | authenticated but not an administrator |
| 404 | not found **or not permitted** (indistinguishable by design) |
| 409 | duplicate upload / email already registered |
| 413 / 415 | upload too large / unsupported type or content |
| 422 | validation error |
| 429 | rate limited, with `Retry-After` |

## Auth

| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | creates a **new** organization and its first admin; disable with `ALLOW_PUBLIC_REGISTRATION=false` |
| POST | `/auth/login` | `{email, password}` -> `{access_token, refresh_token, expires_in}` |
| POST | `/auth/refresh` | rotates the refresh token; replaying an old one revokes the whole family |
| GET | `/auth/me` | profile, roles, groups, `is_admin` |

## Documents

| Method | Path | Access |
|---|---|---|
| POST | `/documents/upload` | admin. multipart: `file`, optional `title`, `group_ids` (comma separated), `visibility` (`restricted` default or `public`). Returns `202` |
| GET | `/documents` | only documents the caller may read |
| GET | `/documents/{id}` and `/documents/{id}/status` | permitted users |
| POST | `/documents/{id}/permissions` | admin. `{group_ids, visibility}`; invalidates cached answers |
| DELETE | `/documents/{id}` | admin. removes chunks and file |
| GET | `/documents/chunks/{chunk_id}` | source preview, only if the caller may read the parent document |

## Chat

| Method | Path | Notes |
|---|---|---|
| POST | `/chat/query` | `{question, session_id?}` -> full `AnswerResponse` |
| POST | `/chat/query/stream` | Server-Sent Events: `retrieval_started`, `sources_ready`, `token`, `completed`, `error` |
| GET / POST | `/chat/sessions` | list / create; sessions are private to their owner (even admins get 404) |
| GET | `/chat/sessions/{id}` | history; citations are re-filtered against the caller's **current** permissions |
| POST | `/chat/feedback` | `{message_id, rating: 1 | -1}` |

`AnswerResponse`:

```json
{
  "answer": "A deployment must be rolled back immediately if the error rate exceeds 2 percent ... [C1]",
  "refused": false,
  "refusal_reason": null,
  "citations": [{"citation_id": "C1", "document_id": "...", "document_title": "Engineering Deployment Runbook",
                 "page_number": 2, "section_title": "Rollback Policy", "chunk_id": "...",
                 "quote": "must be rolled back immediately if the error rate exceeds 2 percent", "relevance_score": 0.81}],
  "retrieved": [{"chunk_id": "...", "rrf_score": 0.032, "rerank_score": null, "final_score": 0.81,
                 "authorization_reason": "group:engineering", "excerpt": "..."}],
  "confidence": 0.77,
  "retrieval_summary": {"candidate_count": 14, "returned_chunk_count": 3, "vector_search_used": true,
                        "keyword_search_used": true, "reranker_used": false, "reranker": "none", "cache_hit": false},
  "performance": {"total_latency_ms": 41.2, "retrieval_latency_ms": 22.0, "llm_latency_ms": 3.1, "estimated_cost_usd": 0.0},
  "session_id": "...", "message_id": "...", "degraded": false
}
```

When there is not enough authorized evidence: `answer` is exactly
`I don't know based on the available authorized documents.`, `refused` is `true`, and `citations`/`retrieved` are empty.
`retrieval_summary.cache_hit` is reported only to administrators.

## Admin (admin only)

`GET /admin/organization`, `GET|POST /admin/groups`, `POST /admin/users`,
`POST /admin/users/{id}/groups`, `POST /admin/users/{id}/roles` (admins cannot remove their own admin role).

## Audit, metrics, evaluation (admin only, tenant-scoped)

- `GET /audit/logs?event_type=&decision=&limit=`, `GET /audit/logs/{id}`
- `GET /metrics/overview` (+ `latency`, `cost`, `quality`, `cache`), filterable by `model`, `prompt_version`,
  `retrieval_config_version`, `since`, `until`
- `POST /evaluations/run`, `GET /evaluations/runs`, `GET /evaluations/runs/{id}`

## Health

`GET /health` (liveness), `GET /ready` (Postgres + pgvector + Redis; `503` when not ready).