# Security model

## Goal and threat model

Prevent **any** content a user is not authorized to read from reaching them through answers, citations, source previews,
cache, logs or errors, in a multi-tenant system where an LLM sits between the data and the user.

Considered attackers: a user in another tenant; a user in the same tenant but a different group; a user who guesses or
replays ids; a user who writes prompt-injection text (in a question or inside an uploaded document); a user trying to
poison or read another user's cache entry; a revoked user with a still-valid token or a still-cached answer.
Out of scope: a compromised database superuser, a compromised host, and malicious administrators of the same tenant.

## Layers (defense in depth)

1. **Authentication.** Argon2id password hashes; short-lived HS256 access JWTs (algorithm pinned, `exp`/`type` checked,
   `alg=none` and wrong-key tokens rejected); refresh tokens are random, stored only as SHA-256 hashes, **rotated on use**,
   and re-use of a rotated token revokes the whole family. Login errors are identical for unknown user and wrong password.
2. **Authorization from the database, not the token.** Roles and groups are loaded per request, so removing a user from a
   group takes effect immediately. The token only carries identity and the organization.
3. **Retrieval-time SQL filter.** `get_authorized_chunk_filters(organization_id, user_id, user_role_ids, user_group_ids)`
   builds one predicate used by **both** vector and keyword search: same organization AND document `ready` AND
   (admin OR `visibility = 'public'` OR the document has a permission row for one of the user's groups). Documents default
   to `restricted` (fail-closed); a user with no groups sees only public documents. Filtering happens in the query, never after
   fetching, so unauthorized rows are not even candidates (and cannot influence ranking, scores or counts).
4. **PostgreSQL Row Level Security.** Enabled and **forced** on `documents`, `document_chunks`, `document_group_permissions`
   with `organization_id = current_setting('app.current_org', true)`. If the tenant is not set the policy matches nothing
   (fail-closed). Composite foreign keys also guarantee a chunk, group link or membership cannot point across tenants.
   RLS is bypassed by superusers, so the API connects as the non-superuser role `eka_app` (created by
   `deploy/postgres/init-app-role.sh`); a test asserts the runtime role is neither superuser nor `BYPASSRLS`.
5. **Server-built citations.** The model may only *select* citation ids (`C1`...) from the authorized context. Citations,
   quotes and page numbers are rebuilt from the authorized chunks; invented ids are dropped, and an answer with no valid
   citation is converted into a refusal.
6. **Evidence threshold.** If the best authorized chunk is below the threshold the LLM is not called at all.
7. **Uniform 404.** Missing, other-tenant and not-permitted resources return the same 404 body, so ids are not an existence oracle.
   The refusal for "exists but forbidden" is byte-identical to the refusal for "does not exist".

## Cache safety

Key = `org | user | permission hash | normalized question | retrieval config version | prompt version | model | threshold | tenant ACL epoch`.
Different users never share an entry. The permission hash covers role and group ids, so a group change produces new keys.
The tenant **epoch** is incremented on upload, delete, permission change and user group/role change, which invalidates every
cached answer of that tenant at once (verified by tests: revoke access -> the next identical question is refused).
Cached payloads contain only already-authorized content for that exact principal.

## Prompt injection

- User input is normalized (control characters removed, length capped) and scanned; suspicious input is **flagged in the audit
  log**, not trusted, and it can never change authorization because authorization is not decided by the model.
- Retrieved text is wrapped in `<passage id=...>` data blocks; forged delimiters inside documents are neutralized and the system
  prompt states that context is untrusted data. The offline fallback LLM is purely extractive.
- Because the model only ever receives chunks the user could already read, the worst successful injection is still limited to
  the user's own permissions.

## Uploads

Admin only; size cap (default 25 MB); extension allow-list (PDF, DOCX, TXT, MD); declared MIME must match; magic bytes checked
(`%PDF-`, ZIP header); text must be UTF-8 without NUL bytes; filenames sanitized (no path components); storage path is derived
from tenant and document ids, never from the filename; duplicate content per tenant is rejected. Extracted text is never executed.

## Logging, errors, audit

- JSON logs carry request id, ids and hashes. They never contain tokens, passwords, question text or restricted chunk text
  (covered by a test that greps captured output).
- Unhandled exceptions return a generic 500 with a request id; provider errors are mapped to coarse categories.
- The audit log records login, register, upload, delete, permission/role/group changes, evaluation runs and every chat query with
  decision (`allowed`/`refused`/`error`), document and chunk **ids**, the groups used and an injection flag. Audit rows are
  tenant-scoped and readable only by tenant admins.

## Network and containers

- All published ports bind to `127.0.0.1`. **Documented exception:** inside the backend container uvicorn listens on `0.0.0.0`
  because a container's loopback is not reachable from the host; the only exposure path is the compose port mapping
  `127.0.0.1:8000:8000`. In Cloud Run the platform terminates TLS in front of the container.
- Images come from the Red Hat registry (UBI Python / Node / nginx), run as UID 1001, with `cap_drop: ALL`,
  `no-new-privileges` and a read-only root filesystem in compose. The upstream `pgvector/pgvector` and `redis` images are used
  locally because the Red Hat catalogue has no pgvector build and its Redis image needs registry login; see
  [deployment.md](deployment.md) for the production substitution.
- TLS 1.2+ is expected end to end in production (managed Postgres, Redis with TLS, HTTPS load balancer). Certificate validation is
  never disabled by the application. Security headers (nosniff, DENY framing, no-referrer, HSTS in production, CSP on the web tier).
- Secrets come from environment variables / Secret Manager. `.env` is git-ignored and the repository contains no credentials;
  CI uses throwaway values for service containers only.

## Tests that prove it (`backend/tests/security`)

Tenant A vs B (retrieval, ids, admin actions, audit, metrics, sessions); HR vs finance payroll; engineer vs budget/HR;
vector **and** keyword path filtering; prompt injection in questions and inside an uploaded document; direct chunk/document id
manipulation; unknown vs forbidden id indistinguishable; identical question from different groups (cache); group revocation
despite cache; delete and restrict take effect immediately; not-ready documents never retrieved; RLS hides rows without a tenant,
scopes to the bound tenant and blocks cross-tenant writes; runtime role is not superuser; no leaks in errors or logs; forged,
expired and `alg=none` tokens rejected; another tenant's evaluation results are not shown in metrics.