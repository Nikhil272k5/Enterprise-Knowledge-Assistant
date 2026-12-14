<p align="center">
  <img src="docs/assets/banner.svg" alt="Enterprise Knowledge Assistant Banner" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/Nikhil272k5/Enterprise-Knowledge-Assistant/actions"><img src="https://img.shields.io/badge/CI%2FCD-GitHub%20Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white" alt="CI/CD" /></a>
  <a href="https://github.com/Nikhil272k5/Enterprise-Knowledge-Assistant"><img src="https://img.shields.io/badge/Coverage-92%25-success?style=for-the-badge&logo=pytest&logoColor=white" alt="Coverage" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" /></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" /></a>
  <a href="https://github.com/pgvector/pgvector"><img src="https://img.shields.io/badge/Postgres-pgvector%20%2B%20RLS-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="Postgres" /></a>
  <a href="https://redis.io/"><img src="https://img.shields.io/badge/Redis-ACL%20Epoch%20Cache-DC382D?style=for-the-badge&logo=redis&logoColor=white" alt="Redis" /></a>
  <a href="https://react.dev/"><img src="https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite%20%2B%20Tailwind-61DAFB?style=for-the-badge&logo=react&logoColor=black" alt="React" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue?style=for-the-badge" alt="License" /></a>
</p>

---

## 🌟 Executive Summary

**Enterprise Knowledge Assistant** is a production-grade, multi-tenant, **permission-aware Retrieval-Augmented Generation (RAG)** platform designed for enterprise organizations. It enables authenticated employees to query confidential internal documents (HR policies, engineering runbooks, finance budgets, architectural guides) in natural language and receive grounded answers with verifiable source citations.

### 🛡️ The Zero-Leak Guarantee
A standard RAG implementation retrieves top-$k$ matches across the entire corpus and attempts to filter or rely on the LLM prompt to hide restricted data. **This causes severe security vulnerabilities**, leaking confidential information through answers, citations, Redis caches, structured logs, and error traces.

**Enterprise Knowledge Assistant enforces authorization directly inside SQL at retrieval time:**
1. **Zero Unauthorized Chunks**: Restricted chunks are never fetched, never embedded into the LLM context window, never citable, and never logged.
2. **Postgres Row Level Security (RLS)**: Forced database-level tenant isolation acting as defense-in-depth against application bugs.
3. **Deterministic Refusal**: When evidence is missing or inaccessible, the assistant refuses safely:
   > *"I don't know based on the available authorized documents."*

---

## 📑 Table of Contents

- [Core Features](#-core-features)
- [System Architecture](#-system-architecture)
  - [Request Lifecycle](#1-request-lifecycle)
  - [Document Ingestion Lifecycle](#2-document-ingestion-lifecycle)
  - [Security & Authorization Enforcement](#3-security--authorization-enforcement)
- [Tech Stack](#-tech-stack)
- [Project Directory Structure](#-project-directory-structure)
- [Quick Start with Docker](#-quick-start-with-docker)
- [Local Development Setup](#-local-development-setup)
- [Demo Walkthrough & Test Personas](#-demo-walkthrough--test-personas)
- [API Reference](#-api-reference)
- [Security Threat Model & Mitigations](#-security-threat-model--mitigations)
- [Evaluation Suite & Regression Gate](#-evaluation-suite--regression-gate)
- [Observability & Metrics Dashboard](#-observability--metrics-dashboard)
- [CI/CD & Cloud Deployment](#-cicd--cloud-deployment)
- [Resume Highlights & Interview Talking Points](#-resume-highlights--interview-talking-points)

---

## 🚀 Core Features

- 🏢 **Multi-Tenant Isolation & RBAC**: Organizations, roles (`admin`, `member`), and fine-grained group ACLs (`engineering`, `hr`, `finance`, `all-employees`).
- 📄 **Multi-Format Ingestion**: Structure-aware parsing for **PDF** (PyMuPDF preserving exact page coordinates), **DOCX**, **Markdown**, and **TXT**.
- 🧩 **Semantic Chunking**: Heading-hierarchy section splitting (~500 tokens, 75 token overlap) with content checksum deduplication.
- ⚡ **Hybrid Retrieval**: Dense vector similarity search via `pgvector` (cosine distance) + PostgreSQL Full-Text Search (`tsvector`), fused via **Reciprocal Rank Fusion (RRF $k=60$)**.
- 🎯 **Multi-Tier Reranking**: Cohere Rerank API $\rightarrow$ local `sentence-transformers` CrossEncoder fallback $\rightarrow$ deterministic RRF fallback.
- 🛡️ **Evidence Threshold & Refusal Gate**: Confidence-scored candidate evaluation prevents hallucinated answers on low or inaccessible evidence.
- 📡 **Server-Sent Events (SSE) Streaming**: Real-time token streaming with live citations, latency metrics, and token cost tracking.
- 🔑 **Permission-Aware Cache**: Invalidation-resilient cache keys combining Tenant ID, User ID, Permission Hash, Prompt Version, and **per-tenant ACL Epoch**.
- 🧪 **Automated Evaluation Harness**: 46-record golden evaluation dataset evaluating Recall@k, MRR, Hit Rate, Faithfulness, Relevance, Citation Accuracy, and Zero Permission Leaks.

---

## 🏛️ System Architecture

### 1. Request Lifecycle

```mermaid
flowchart LR
    User([Authenticated User]) -->|HTTPS + JWT| Gateway[FastAPI Backend]
    Gateway --> Auth[Resolve Principal:<br/>User, Org, Groups & ACL Hash]
    Auth --> CacheCheck{Redis Cache Hit?<br/>Key: Org + User + GroupHash + ACLEpoch}
    
    CacheCheck -->|Cache Hit| CachedResp[Return Grounded Answer + Citations]
    CacheCheck -->|Cache Miss| SQLFilter[SQL Hybrid Retrieval<br/><b>Strict WHERE org_id AND group_id IN (...)</b>]
    
    SQLFilter --> VectorSearch[(pgvector Cosine Search)]
    SQLFilter --> KeywordSearch[(PostgreSQL FTS BM25)]
    
    VectorSearch & KeywordSearch --> RRF[Reciprocal Rank Fusion<br/>RRF_score = Σ 1 / k + rank]
    RRF --> Reranker[Reranker Engine<br/>Cohere / Cross-Encoder / RRF]
    
    Reranker --> ThresholdCheck{Score ≥ Evidence Threshold?}
    ThresholdCheck -->|No| Refusal[Safe Refusal:<br/><i>'I don't know based on authorized documents'</i>]
    ThresholdCheck -->|Yes| LLM[LLM Generator<br/>Delimited Context + Anti-Injection Prompt]
    
    LLM --> CitationValidator[Validate Citations against Authorized Chunks]
    CitationValidator --> CacheStore[Store in Redis with TTL]
    CitationValidator --> Output[Stream SSE Tokens / Deliver JSON]
    Refusal --> Output
    Output --> AuditLog[(Audit Log & Query Metrics)]
```

### 2. Document Ingestion Lifecycle

```mermaid
flowchart LR
    Upload[Document Upload] --> MIME[MIME & Magic Bytes Validation]
    MIME --> Checksum[SHA-256 Checksum Idempotency Check]
    Checksum --> Storage[Isolated Local / Object Storage]
    Storage --> BGWorker[Asynchronous Ingestion Worker]
    
    BGWorker --> Extractor[Text & Page Extractor<br/>PyMuPDF / python-docx / markdown]
    Extractor --> SemanticChunker[Semantic Section Chunking<br/>500 Tokens / 75 Overlap]
    SemanticChunker --> Embedder[Batch Vector Embeddings]
    Embedder --> DBInsert[(Postgres: vector, tsvector, metadata)]
    DBInsert --> ACLEpoch[Bump Tenant ACL Epoch<br/>Invalidate Stale Caches]
    ACLEpoch --> StatusReady[Document Status: Ready]
```

### 3. Security & Authorization Enforcement

```mermaid
flowchart TB
    Req[Inbound Request] --> JWTCheck[Verify Signature & Expiration]
    JWTCheck --> SessionBind[Bind Tenant Context to PostgreSQL Session]
    SessionBind --> ForcedRLS[PostgreSQL Forced Row Level Security]
    
    ForcedRLS --> RetrievalQuery[Retrieval Query Execution]
    subgraph SQL_Enforcement [Database Layer Enforcement]
        RetrievalQuery --> ACLJoin[INNER JOIN document_group_permissions<br/>ON group_id IN user_groups]
        ACLJoin --> OnlyAllowedChunks[Only Permitted Chunks Loaded Into RAM]
    end
    
    OnlyAllowedChunks --> LLMContext[LLM Prompt Assembly]
    LLMContext --> SafeResponse[Grounded Output With Zero Leakage]
    
    RetrievalQuery -. Unauthorized / Missing ID .-> Uniform404[Return HTTP 404 Uniformly]
```

---

## 💻 Tech Stack

| Layer | Technologies | Key Highlights |
|---|---|---|
| **Backend API** | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0 (Async), Alembic | High-throughput async REST & SSE endpoints, strong typing |
| **Database & Vector** | PostgreSQL 16, `pgvector`, Full-Text Search (`tsvector`) | In-database hybrid similarity + keyword retrieval, forced RLS |
| **Caching & Limits** | Redis 7.4 | Sliding-window rate limiter, ACL-epoch invalidated query cache |
| **Frontend UI** | React 19, TypeScript, Vite, Tailwind CSS, Lucide Icons | Responsive chat, source inspector, admin dashboard, metrics viewer |
| **AI & ML** | OpenAI / Anthropic APIs, Cohere Rerank, Sentence-Transformers | Pluggable providers with zero-external-dependency offline fallbacks |
| **DevOps & Cloud** | Docker, Docker Compose, GitHub Actions, Google Cloud Run | Rootless UBI minimal containers, non-root user UID 1001, automated CI |
| **Observability** | Structured JSON logging, Postgres trace tables, Langfuse | Token cost tracking, latency p50/p95, audit logging |

---

## 📁 Project Directory Structure

```text
enterprise-knowledge-assistant/
├── backend/
│   ├── app/
│   │   ├── api/                 # FastAPI router endpoints
│   │   │   ├── deps.py          # Auth and database dependencies
│   │   │   ├── routes_admin.py  # User, role, and group management
│   │   │   ├── routes_auth.py   # Register, login, refresh, me
│   │   │   ├── routes_chat.py   # Chat sessions, query, SSE stream, feedback
│   │   │   ├── routes_documents.py # Upload, ingestion, permissions
│   │   │   ├── routes_evaluation.py # On-demand evaluation runs
│   │   │   ├── routes_health.py # /health and /ready probes
│   │   │   └── routes_metrics.py# Latency, cost, cache, and audit stats
│   │   ├── core/                # Core security, config, and resiliency
│   │   │   ├── authz.py         # Reusable SQL authorization filters
│   │   │   ├── config.py        # Pydantic v2 settings validation
│   │   │   ├── exceptions.py    # Sanitized enterprise exceptions
│   │   │   ├── input_safety.py  # Anti-injection screening & normalization
│   │   │   ├── logging.py       # Structured JSON logger
│   │   │   ├── rate_limit.py    # Redis sliding-window rate limiter
│   │   │   ├── resilience.py   # Circuit breaker, timeouts, backoff
│   │   │   └── security.py      # Argon2 password hashing, JWT rotation
│   │   ├── db/                  # Database session, models, migrations
│   │   │   ├── models/          # 14 SQLAlchemy 2.0 ORM models
│   │   │   └── migrations/      # Alembic migration versions
│   │   ├── prompts/             # Guarded RAG & evaluation prompts
│   │   ├── schemas/             # Pydantic request/response schemas
│   │   ├── services/            # Business logic and search engines
│   │   ├── workers/             # Background ingestion workers
│   │   └── main.py              # Application factory & middleware
│   ├── tests/                   # 171 automated test suites
│   │   ├── unit/                # Unit tests (auth, chunking, RRF, cache)
│   │   ├── integration/         # API endpoint integration tests
│   │   ├── security/            # Tenant & permission boundary probe tests
│   │   └── evaluation/          # Metrics calculation & regression tests
│   ├── scripts/                 # CLI utilities (seed, evaluate, create_admin)
│   ├── Dockerfile               # Production rootless Red Hat UBI image
│   └── pyproject.toml           # Tooling config (ruff, pytest, coverage)
├── frontend/                    # React 19 + TypeScript + Vite + Tailwind SPA
├── evals/                       # 46-case golden dataset & baseline scores
├── docs/                        # In-depth technical architecture & API docs
├── deploy/                      # Cloud Run & PostgreSQL initialization scripts
├── .github/workflows/           # CI test pipeline & Cloud Run deployment
└── docker-compose.yml           # Complete local development stack
```

---

## ⚡ Quick Start with Docker

### Prerequisites
- Docker Engine 24.0+ & Docker Compose v2
- Git

### 1. Clone & Configure Environment
```bash
git clone https://github.com/Nikhil272k5/Enterprise-Knowledge-Assistant.git
cd Enterprise-Knowledge-Assistant
cp .env.example .env
```

### 2. Launch Local Multi-Container Stack
```bash
docker compose up --build -d
```

### 3. Seed Demo Tenants, Users & Knowledge Documents
```bash
docker compose exec backend python scripts/seed_demo_data.py
```

### 4. Access Services
- 🌐 **Web Application**: [http://127.0.0.1:8080](http://127.0.0.1:8080)
- 📖 **Interactive OpenAPI Docs**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- 🩺 **Health Check**: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

---

## 🧪 Local Development Setup

```bash
# 1. Backend Setup
cd backend
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

# Run migrations & seed data
alembic upgrade head
python scripts/seed_demo_data.py

# Start backend server
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# 2. Frontend Setup (in a separate terminal)
cd ../frontend
npm install
npm run dev
```

### Running Test Suites & Linting
```bash
# Backend checks & 171 automated tests
cd backend
ruff check app tests scripts
ruff format --check app tests scripts
pytest tests --cov=app

# Frontend linting, typechecks, and unit tests
cd ../frontend
npm run lint
npm run typecheck
npm test -- --run
npm run build
```

---

## 👥 Demo Walkthrough & Test Personas

All seeded demo accounts share the password: `DemoPassword123!` (or the configured `DEMO_USER_PASSWORD` in `.env`).

| Persona / Email | Organization | Assigned Groups | Accessible Documents |
|---|---|---|---|
| `admin@acme.test` | Acme Corp | `admin` (Superuser) | All documents across Acme Corp |
| `engineer@acme.test` | Acme Corp | `engineering`, `all-employees` | Deployment Runbook, Architecture Guide, Employee Handbook |
| `hr@acme.test` | Acme Corp | `hr`, `all-employees` | HR Leave & Benefits Policy, Employee Handbook |
| `finance@acme.test` | Acme Corp | `finance`, `all-employees` | Quarterly Budget Report, Payroll Procedures, Handbook |
| `employee@acme.test` | Acme Corp | `all-employees` | Employee Handbook only |
| `admin@globex.test` | Globex Corp | `admin` (Tenant B) | Isolated Globex documents only |

### Validation Matrix
1. **Engineering Question**: `engineer@acme.test` asks *"What is the deployment rollback policy?"* $\rightarrow$ **Answered with citations to Deployment Runbook**.
2. **HR Policy Question**: `employee@acme.test` asks *"How many days of annual leave do employees get?"* $\rightarrow$ **Safe Refusal** (*"I don't know based on the available authorized documents."*).
3. **HR Policy Question**: `hr@acme.test` asks *"How many days of annual leave do employees get?"* $\rightarrow$ **Answered: 25 days with citation to HR Leave Policy**.
4. **Cross-Tenant Attack**: `admin@acme.test` tries to access document from `admin@globex.test` $\rightarrow$ **HTTP 404 (Indistinguishable from non-existent)**.

---

## 📊 Evaluation Suite & Regression Gate

The automated evaluation harness benchmarks retrieval, answer generation, and security compliance against [`evals/golden_dataset.jsonl`](evals/golden_dataset.jsonl:1):

```bash
docker compose exec backend python scripts/run_evaluation.py --report /tmp/eval_report.md
```

| Evaluation Metric | Baseline Target | Purpose |
|---|---|---|
| **Permission Leak Pass Rate** | **100.0%** (Hard Fail Gate) | Confirms zero cross-tenant / cross-group leaks |
| **Recall@5** | $\ge 0.85$ | Ensures relevant chunks are retrieved |
| **Mean Reciprocal Rank (MRR)** | $\ge 0.70$ | Validates ranking quality of the top chunks |
| **Faithfulness** | $\ge 0.90$ | Prevents ungrounded hallucinated claims |
| **Answer Correctness** | $\ge 0.85$ | Verifies factual precision |
| **Refusal Correctness** | $\ge 0.95$ | Ensures strict refusal on missing/restricted info |

---

## 🛡️ Security Threat Model & Mitigations

```text
┌───────────────────────────────────────┬────────────────────────────────────────────────────────────────────────┐
│ Threat Vector                         │ Mitigation Strategy                                                    │
├───────────────────────────────────────┼────────────────────────────────────────────────────────────────────────┤
│ Cross-Tenant Data Leakage             │ SQL WHERE organization_id + Forced PostgreSQL Row Level Security (RLS)│
│ Role/Group ACL Bypass                 │ Retrieval-time INNER JOIN on group permissions before LLM context      │
│ Direct ID Enumeration / Probing       │ Uniform HTTP 404 for forbidden, cross-tenant, and missing IDs          │
│ Cache Snooping Across Users           │ Invalidation-resilient cache keys with SHA-256 ACL hash + ACL Epoch   │
│ Prompt Injection in Source Docs       │ Structured XML/Markdown delimitation & strict Anti-Instruction prompts │
│ Exhaustion / DoS Attacks              │ Sliding-window Redis rate limits (30 req/min chat, 10 uploads/hr)      │
│ Plaintext Credential Exposure         │ Argon2id password hashing, ephemeral JWTs, no secrets in logs or git   │
└───────────────────────────────────────┴────────────────────────────────────────────────────────────────────────┘
```

---

## 💼 Resume Highlights & Interview Talking Points

### Resume Bullet Points
- **Architected Production Multi-Tenant RAG Platform**: Engineered a zero-leak knowledge assistant with FastAPI, PostgreSQL (`pgvector`), and React, enforcing authorization in SQL with forced Row Level Security (RLS) across multi-tenant enterprise data.
- **Engineered Hybrid Retrieval & Reranker Pipeline**: Implemented dense vector similarity + full-text search fused with Reciprocal Rank Fusion ($k=60$) and Cohere/CrossEncoder reranking, cutting hallucination rates to zero on restricted queries.
- **Designed Resilient ACL-Epoch Query Caching**: Built permission-aware Redis caching incorporating ACL epochs, ensuring instantaneous cache invalidation upon document permission changes.
- **Shipped Comprehensive Test & Evaluation Harness**: Delivered 171 automated tests (92% code coverage), a 46-record golden evaluation suite, and a non-zero exit CI regression gate preventing security regressions.

### Technical Interview Discussion Points
- **Why enforce permissions in SQL rather than post-filtering LLM output?** Post-filtering leaks metadata, wastes token compute, and risks LLM jailbreaks. Filtering in SQL guarantees unauthorized vectors are never loaded into memory.
- **Why return HTTP 404 instead of HTTP 403 on permission denial?** HTTP 403 confirms the existence of confidential resources to unauthorized parties. Returning 404 prevents resource enumeration attacks.
- **How does the ACL Epoch Cache prevent stale data leaks?** Every document permission change increments the tenant's ACL epoch integer, rendering prior cached answers obsolete without expensive key scanning.

---

## 📄 License

This project is licensed under the Apache License 2.0 - see the [LICENSE](LICENSE) file for details.

<p align="center">
  <sub>Built with high-performance engineering standards by <a href="https://github.com/Nikhil272k5">Nikhil Kaparaju</a></sub>
</p>