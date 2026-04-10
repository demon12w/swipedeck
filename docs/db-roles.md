# Database Roles — SwipeDeck

## Overview

SwipeDeck uses two PostgreSQL roles following the principle of least privilege:

1. **`swipedeck_migrator`** — Owns the schema. Used only by Alembic for migrations.
2. **`swipedeck_app`** — DML only (SELECT, INSERT, UPDATE, DELETE). Used by the running application. Has INSERT-only on `audit_log`.

This separation ensures:
- The running application **cannot** alter table structures (prevents accidental or malicious schema changes)
- The audit log is **append-only** at the database level (the app cannot edit or delete audit entries)
- If the application is compromised, the attacker cannot DROP tables or ALTER columns

---

## Role: `swipedeck_migrator`

**Purpose**: Schema management. Runs DDL (CREATE TABLE, ALTER TABLE, DROP).

**Used by**: Alembic migrations only. Never by the running application.

```sql
-- Create the migrator role
CREATE ROLE swipedeck_migrator WITH LOGIN PASSWORD 'CHANGE_ME_MIGRATOR_PASSWORD';

-- Create the database (if not exists)
CREATE DATABASE swipedeck OWNER swipedeck_migrator;

-- Grant full schema privileges
\c swipedeck
GRANT ALL PRIVILEGES ON SCHEMA public TO swipedeck_migrator;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO swipedeck_migrator;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO swipedeck_migrator;

-- Future tables created by migrator are also owned by migrator
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT ALL PRIVILEGES ON TABLES TO swipedeck_migrator;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT ALL PRIVILEGES ON SEQUENCES TO swipedeck_migrator;
```

---

## Role: `swipedeck_app`

**Purpose**: Application runtime. DML only — no DDL (can't CREATE/ALTER/DROP tables).

**Used by**: The FastAPI application at runtime.

```sql
-- Create the app role
CREATE ROLE swipedeck_app WITH LOGIN PASSWORD 'CHANGE_ME_APP_PASSWORD';

-- Grant connection to the database
GRANT CONNECT ON DATABASE swipedeck TO swipedeck_app;

-- Grant usage on schema
\c swipedeck
GRANT USAGE ON SCHEMA public TO swipedeck_app;

-- Grant DML on all tables (SELECT, INSERT, UPDATE, DELETE)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO swipedeck_app;

-- Grant sequence usage (needed for auto-incrementing IDs, though we use UUIDs)
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO swipedeck_app;

-- Future tables: grant DML automatically
ALTER DEFAULT PRIVILEGES FOR ROLE swipedeck_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO swipedeck_app;
ALTER DEFAULT PRIVILEGES FOR ROLE swipedeck_migrator IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO swipedeck_app;

-- ── AUDIT LOG: INSERT ONLY ──────────────────────────────
-- Revoke UPDATE and DELETE on audit_log specifically.
-- The app can only INSERT — never modify or delete audit entries.
-- This is critical for compliance and forensics.
REVOKE UPDATE, DELETE ON audit_log FROM swipedeck_app;
```

---

## Why Two Roles?

| Scenario | `swipedeck_migrator` | `swipedeck_app` |
|----------|---------------------|-----------------|
| CREATE TABLE | ✅ | ❌ |
| ALTER TABLE | ✅ | ❌ |
| DROP TABLE | ✅ | ❌ |
| SELECT | ✅ | ✅ |
| INSERT | ✅ | ✅ |
| UPDATE | ✅ | ✅ (except audit_log) |
| DELETE | ✅ | ✅ (except audit_log) |

### Threat model

- **SQL injection via app**: Even if an attacker gets arbitrary SQL execution through the app, they cannot `DROP TABLE users` or `ALTER TABLE users ADD COLUMN backdoor`. The app role doesn't have DDL privileges.
- **Audit tampering**: An attacker with app-level access cannot delete or modify audit log entries. The entries persist for forensic investigation.
- **Accidental schema changes**: A bug in application code cannot accidentally run DDL.

---

## Usage in Configuration

```env
# .env for the running application
DATABASE_URL=postgresql+asyncpg://swipedeck_app:app_password@localhost:5432/swipedeck

# alembic.ini or Alembic env override for migrations
# (set in env.py via get_settings(), override for migrations only)
DATABASE_URL=postgresql+asyncpg://swipedeck_migrator:migrator_password@localhost:5432/swipedeck
```

---

## References

- PostgreSQL GRANT: https://www.postgresql.org/docs/current/sql-grant.html
- PostgreSQL CREATE ROLE: https://www.postgresql.org/docs/current/sql-createrole.html
- OWASP Principle of Least Privilege: https://owasp.org/www-community/Access_Control
- PostgreSQL ALTER DEFAULT PRIVILEGES: https://www.postgresql.org/docs/current/sql-alterdefaultprivileges.html
