.PHONY: run test lint migrate check format install

# ── Development ──────────────────────────────────────────────────

run:  ## Start dev server with auto-reload
	uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

install:  ## Install all dependencies
	uv sync

# ── Database ─────────────────────────────────────────────────────

migrate:  ## Run pending migrations
	uv run alembic upgrade head

migration:  ## Create a new migration (usage: make migration msg="add users table")
	uv run alembic revision --autogenerate -m "$(msg)"

downgrade:  ## Rollback last migration
	uv run alembic downgrade -1

# ── Quality ──────────────────────────────────────────────────────

lint:  ## Run ruff linter
	uv run ruff check app/ tests/

format:  ## Format code with ruff
	uv run ruff format app/ tests/

typecheck:  ## Run mypy type checker
	uv run mypy app/

test:  ## Run test suite
	uv run pytest tests/ -v

# ── All checks ───────────────────────────────────────────────────

check: lint typecheck test  ## Run all quality checks
	@echo "All checks passed."

# ── Help ─────────────────────────────────────────────────────────

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-15s\033[0m %s\n", $$1, $$2}'
