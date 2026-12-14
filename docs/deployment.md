# Deployment

## Local (Docker Compose)

```bash
cp .env.example .env        # replace every CHANGE_ME with a strong random value
docker compose up --build -d
docker compose exec backend python scripts/seed_demo_data.py
open http://127.0.0.1:8080  # UI;  API docs: http://127.0.0.1:8000/docs
```

Services: `postgres` (pgvector/pgvector:pg16, runs `deploy/postgres/init-app-role.sh` on first start to create the
non-superuser `eka_app` role), `redis` (password protected), `backend` (UBI Python 3.12, runs `alembic upgrade head` as the owner
role then serves as `eka_app`), `frontend` (UBI nginx, proxies `/api` to the backend). Ports are published on `127.0.0.1` only.

Two database URLs matter: `DATABASE_URL` (runtime, **must** be a non-superuser or RLS is bypassed) and
`MIGRATION_DATABASE_URL` (owner; used only by Alembic).

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `APP_ENV` | `development`, `test`, `production` (production requires a >=32-char `JWT_SECRET_KEY`, hides `/docs`, adds HSTS) | `development` |
| `DATABASE_URL`, `MIGRATION_DATABASE_URL` | Postgres URLs (see above) | required |
| `REDIS_URL` | cache + rate limit; empty = in-process (single replica) | empty |
| `JWT_SECRET_KEY` | token signing key | required in production |
| `ACCESS_TOKEN_EXPIRE_MINUTES` / `REFRESH_TOKEN_EXPIRE_DAYS` | token lifetimes | 30 / 7 |
| `ALLOW_PUBLIC_REGISTRATION` | anyone can create a *new* tenant; set `false` in production | `true` |
| `CORS_ORIGINS` | allowed browser origins | `http://localhost:5173` |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `COHERE_API_KEY` | optional providers; offline fallbacks otherwise | empty |
| `EMBEDDING_PROVIDER`, `LLM_PROVIDER`, `DEFAULT_LLM_MODEL`, `EMBEDDING_DIM` | provider selection | `auto` |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | optional tracing | empty |
| `STORAGE_PATH`, `MAX_UPLOAD_MB` | uploaded files | `./storage`, 25 |
| `RATE_LIMIT_CHAT_PER_MINUTE`, `RATE_LIMIT_UPLOAD_PER_HOUR`, `RATE_LIMIT_IP_PER_MINUTE`, `RATE_LIMIT_AUTH_PER_MINUTE` | limits | 30 / 10 / 120 / 20 |
| `RETRIEVAL_SCORE_THRESHOLD`, `RERANKER_ENABLED`, `CACHE_TTL_SECONDS` | pipeline tuning | 0.30 / true / 900 |
| `ALERT_*`, `EVAL_REGRESSION_THRESHOLD` | dashboard alerts and CI gate | see `.env.example` |
| `DEMO_USER_PASSWORD` | password for seeded demo users (never hard-coded) | required to seed |

Real embedding/reranking models: `pip install -r backend/requirements-ml.txt` (sentence-transformers). Changing the embedding
model changes the vector dimension; re-ingest documents afterwards.

## Google Cloud Run

Workflow: `.github/workflows/deploy-cloud-run.yml` (manual, requires typing `deploy`, runs in the `production` environment so you
can require reviewers).

1. Create Cloud SQL for PostgreSQL 16 with the `vector` extension; create the owner and the `eka_app` role (see
   `deploy/postgres/init-app-role.sh`). Use private IP / the Cloud SQL connector; TLS is enforced by the connector.
2. Create Memorystore (Redis) with AUTH and in-transit encryption, or omit `REDIS_URL` for a single instance.
3. Store `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY` (+ optional provider keys) in Secret Manager.
4. Create an Artifact Registry repository and a **Workload Identity Federation** pool/provider trusted only for this repository
   and branch. Grant the deploy service account `run.admin`, `artifactregistry.writer`, `iam.serviceAccountUser`; grant the runtime
   service account `secretmanager.secretAccessor` and `cloudsql.client`. No JSON keys are created or stored.
5. Set repository **variables** (not secrets): `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_ARTIFACT_REPOSITORY`,
   `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`, `GCP_RUNTIME_SERVICE_ACCOUNT`, `GCP_CLOUDSQL_INSTANCE`.
6. Run the workflow. Migrations run as a one-off Cloud Run job with the owner credentials; the service itself runs with
   `RUN_MIGRATIONS=false` and the restricted `eka_app` credentials.
7. Put both services behind one HTTPS load balancer (`/api/*` -> backend, everything else -> frontend) so the browser stays same-origin.
   Set `ALLOW_PUBLIC_REGISTRATION=false` and create tenants with `scripts/create_admin.py`.

Production image note: swap `pgvector/pgvector` for a managed Postgres with pgvector, and Redis for a managed or Red Hat-registry
Redis image after authenticating to `registry.redhat.io`.

## AWS notes (alternative)

- **Compute:** ECS Fargate (two services behind an ALB with `/api/*` routing) or App Runner. Build the same two images, push to ECR.
- **Database:** RDS or Aurora PostgreSQL 16 with the `pgvector` extension; create `eka_app` and enforce `rds.force_ssl=1`.
- **Cache:** ElastiCache for Redis with AUTH and in-transit encryption.
- **Secrets:** Secrets Manager injected as task-definition secrets; IAM task role with least privilege.
- **Storage:** replace the filesystem `StorageBackend` with an S3 implementation (the interface is `app/services/storage.py`) because
  Fargate disks are ephemeral and multi-replica needs shared storage. The same applies to Cloud Run (use a GCS-backed backend or a
  mounted bucket) - **local-disk storage is a single-instance limitation today**.
- **CI:** GitHub OIDC -> IAM role (no static access keys); migrations as a one-off ECS task.

## Operations checklist

Liveness `/health`, readiness `/ready`; alert on the thresholds shown on the Metrics page; rotate `JWT_SECRET_KEY` (invalidates
sessions) and database passwords via the secret manager; back up Postgres (documents, chunks and audit logs live there).
## Evaluation datasets in containers

The `evals/` directory lives outside the backend build context. `docker-compose.yml` mounts it read-only at `/opt/app-root/src/evals` and sets `EVALS_DIR` accordingly. The root filesystem is read-only, so write reports to `/tmp` (`--report /tmp/eval_report.md`).

