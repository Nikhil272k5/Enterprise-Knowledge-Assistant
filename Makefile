# Convenience targets. On Windows use WSL / Git Bash, or run the underlying commands directly.
.PHONY: up down seed eval test lint fmt frontend-build

up:            ## build and start the stack (needs a populated .env)
	docker compose up --build -d

down:
	docker compose down

seed:          ## load demo tenants, users, groups and documents
	docker compose exec backend python scripts/seed_demo_data.py

eval:          ## run the golden evaluation + regression gate against the seeded stack
	docker compose exec backend python scripts/run_evaluation.py --report /tmp/eval_report.md

test:          ## backend tests (needs Docker for Testcontainers, or TEST_DATABASE_URL)
	cd backend && python -m pytest tests --cov=app

lint:
	cd backend && ruff check app tests scripts && ruff format --check app tests scripts
	cd frontend && npm run lint && npm run typecheck

fmt:
	cd backend && ruff check --fix app tests scripts && ruff format app tests scripts

frontend-build:
	cd frontend && npm ci && npm run build