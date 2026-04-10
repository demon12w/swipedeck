# SwipeDeck Architecture

## Overview

SwipeDeck is a Tinder-style dating app backend built with FastAPI, SQLAlchemy 2.0 (async), and PostgreSQL. The architecture follows a layered pattern: **API → Domain → DB**, with strict boundaries between layers.

---

## Directory Structure

```
app/
├── api/v1/           # HTTP layer — routes, request/response handling
├── core/             # Cross-cutting concerns — config, security, middleware
├── db/               # Data access layer — ORM models, migrations, session
├── domain/           # Business logic — services, rules, computations
├── schemas/          # Pydantic models for request/response validation
└── main.py           # App factory — wires everything together
```

---

## Layer Diagram

```mermaid
graph TB
    Client[Client / Frontend]
    
    subgraph API["API Layer (app/api/v1/)"]
        Auth[auth.py]
        Profiles[profiles.py]
        Photos[photos.py]
        Discovery[discovery.py]
        Swipes[swipes.py]
        Matches[matches.py]
        Messages[messages.py]
        Blocks[blocks.py]
        Reports[reports.py]
    end
    
    subgraph Core["Core Layer (app/core/)"]
        Config[config.py]
        Security[security.py]
        Middleware[middleware.py]
        Errors[errors.py]
        Logging[logging.py]
        SignedURLs[signed_urls.py]
    end
    
    subgraph Domain["Domain Layer (app/domain/)"]
        AuthSvc[auth/service.py]
        AuthDeps[auth/dependencies.py]
        DiscoverySvc[discovery/service.py]
        MatchingSvc[matching/service.py]
        RateLimitSvc[rate_limiting/service.py]
    end
    
    subgraph DB["Data Layer (app/db/)"]
        Base[base.py]
        Models[models/*.py]
        Migrations[migrations/]
    end
    
    subgraph Schemas["Schemas (app/schemas/)"]
        AuthSchema[auth.py]
        ProfileSchema[profiles.py]
        DiscoverySchema[discovery.py]
        MessageSchema[messages.py]
        ModerationSchema[moderation.py]
    end
    
    Client --> API
    API --> Domain
    API --> Schemas
    Domain --> DB
    Core --> |used by all layers| API
    Core --> |used by all layers| Domain
```

---

## Folder-by-Folder Breakdown

### `app/core/` — Cross-cutting Concerns

| File | What Lives In It | Why It Exists | Who Imports It |
|------|-----------------|---------------|----------------|
| `config.py` | `Settings` class (pydantic-settings) | Single source of truth for all configuration. Every env var mapped here. | Everything — imported by middleware, services, routes |
| `security.py` | Argon2id hashing, JWT create/decode | Centralizes all crypto operations. No other file touches passwords or tokens directly. | `auth/service.py`, `auth/dependencies.py` |
| `errors.py` | `DomainException` hierarchy, `ErrorCode` enum, exception handlers | Structured error model. Every domain error maps to stable code + HTTP status. Never leaks internals. | All route handlers, services |
| `logging.py` | structlog configuration, PII redaction | JSON structured logging with request correlation IDs. Strips passwords, emails, tokens, coordinates. | `main.py` (called once at startup) |
| `middleware.py` | Correlation ID, security headers, CORS setup | Every request gets a unique ID. Security headers on every response. CORS strictly configured. | `main.py` |
| `signed_urls.py` | HMAC-SHA256 URL generation + verification | Photos never served from public paths. Signed URLs with expiry control access. | `photos.py` routes |

### `app/api/v1/` — HTTP Route Layer

Each file is a FastAPI `APIRouter`. Routes handle:
1. Parse + validate request (via Pydantic schemas)
2. Call domain service
3. Format response

Routes do NOT contain business logic. They're thin adapters between HTTP and domain.

| File | Endpoints | Auth Required |
|------|-----------|---------------|
| `auth.py` | signup, login, refresh, logout, verify-email, me | Varies (signup/login: none, others: bearer) |
| `profiles.py` | create, get_me, update_me, get_by_id | Bearer |
| `photos.py` | upload, get, download, delete, set_primary | Bearer (download uses signed URL) |
| `discovery.py` | feed | Bearer + verified email |
| `swipes.py` | create_swipe | Bearer + verified email |
| `matches.py` | list, get_by_id | Bearer |
| `messages.py` | send, list, mark_read | Bearer |
| `blocks.py` | block, list, unblock | Bearer |
| `reports.py` | create | Bearer |

### `app/domain/` — Business Logic

| Module | What It Does | Key Design Decisions |
|--------|-------------|---------------------|
| `auth/service.py` | Signup, login, token rotation with family reuse detection, logout | Timing-safe login (always runs Argon2), dummy hash for missing users |
| `auth/dependencies.py` | `get_current_user`, `get_current_verified_user` | FastAPI dependencies that extract + validate JWT, check revocation |
| `discovery/service.py` | Candidate feed query with Haversine distance | Raw SQL for trig functions, parameterized (no f-strings), distance ASC ordering |
| `matching/service.py` | Swipe processing, atomic match creation | Same-transaction match on mutual like, canonical ordering (low < high), race condition handling via unique constraint |
| `rate_limiting/service.py` | Postgres-backed rate limit checks | INSERT + COUNT pattern, with learning notes about Redis alternative |

### `app/db/` — Data Access

| Component | Purpose |
|-----------|---------|
| `base.py` | SQLAlchemy async engine, session factory, `get_db` dependency, `Base` declarative class |
| `models/*.py` | One file per table. ORM mapped classes with constraints, indexes, relationships |
| `migrations/` | Alembic (async-configured). `env.py` imports all models for autogenerate |

### `app/schemas/` — Pydantic Models

Strict separation: `*Create` (input), `*Update` (partial input), `*Response` (output).
All use `extra="forbid"` to reject unknown fields (mass assignment prevention).

---

## Architectural Rules

1. **API → Domain → DB**: Routes never import models directly for writes. They go through domain services. (Reads sometimes query directly for simple lookups.)
2. **No f-string SQL**: All SQL uses parameterized queries or ORM. Documented convention.
3. **No direct model exposure**: ORM models never returned to clients. Always through Pydantic response schemas.
4. **IDOR on every resource**: Every query that touches user data includes the authenticated user's ID in the WHERE clause or a membership check.
5. **Append-only audit log**: Every mutation writes to audit_log. The app DB role has INSERT-only on this table.

---

## Dependency Flow (No Circular Imports)

```
main.py
  └── core/* (config, logging, middleware, errors)
  └── api/v1/* (routes)
        └── schemas/* (validation)
        └── domain/* (business logic)
              └── db/models/* (ORM)
              └── core/security (crypto)
        └── domain/auth/dependencies (auth injection)
              └── db/base (session)
              └── db/models/user (User lookup)
              └── core/security (JWT decode)
```

No layer imports upward. `core/` is imported by all layers but imports none of them.
