# SwipeDeck API

Tinder-style dating app backend built with FastAPI, SQLAlchemy 2.0 (async), and PostgreSQL.

## Quick Start

```bash
# Install dependencies
make install

# Copy and configure environment
cp .env.example .env
# Edit .env with your database credentials and secrets

# Run migrations
make migrate

# Start dev server
make run
```

## Stack

- **Python 3.12+** / **FastAPI** / **Pydantic v2**
- **PostgreSQL 16+** via **asyncpg** + **SQLAlchemy 2.0 async**
- **Alembic** for migrations
- **Argon2id** for password hashing
- **JWT (HS256)** for authentication

## Project Structure

See [docs/architecture.md](docs/architecture.md) for full details.

## Commands

```bash
make run        # Dev server with auto-reload
make test       # Run tests
make lint       # Ruff linter
make format     # Ruff formatter
make migrate    # Run migrations
make check      # All quality checks
```
