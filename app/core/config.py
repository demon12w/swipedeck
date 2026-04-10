"""
Application configuration via pydantic-settings.
All config comes from environment variables or .env file.
Ref: https://docs.pydantic.dev/latest/concepts/pydantic_settings/
"""

from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = swipedeck/
BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """
    Central config. Every field maps to an env var (case-insensitive).
    Secrets MUST come from env, never hardcoded.
    """

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="forbid",  # Reject unknown env vars — fail loud
    )

    # ── App ──────────────────────────────────────────────
    app_name: str = "SwipeDeck"
    app_env: Literal["development", "staging", "production"] = "development"
    debug: bool = False

    # ── Server ───────────────────────────────────────────
    host: str = "0.0.0.0"
    port: int = 8000

    # ── Database ─────────────────────────────────────────
    # asyncpg connection string, e.g.:
    # postgresql+asyncpg://swipedeck_app:password@localhost:5432/swipedeck
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/swipedeck"

    # Connection pool tuning
    db_pool_size: int = 20
    db_max_overflow: int = 10
    db_pool_recycle: int = 3600  # seconds

    # ── JWT ───────────────────────────────────────────────
    # ASSUMPTION: Using HS256 (symmetric). Simpler for single-service deploy.
    # RS256 makes sense when multiple services verify tokens independently.
    # For a monolith learning project, HS256 + strong secret is appropriate.
    # Ref: RFC 8725 §3.2 — https://datatracker.ietf.org/doc/html/rfc8725#section-3.2
    jwt_secret_key: str = "CHANGE-ME-IN-PRODUCTION-USE-AT-LEAST-256-BITS"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30

    # ── CORS ─────────────────────────────────────────────
    # Comma-separated origins, e.g.: "http://localhost:3000,https://app.swipedeck.com"
    cors_allowed_origins: str = "http://localhost:3000"

    @field_validator("cors_allowed_origins")
    @classmethod
    def parse_cors_origins(cls, v: str) -> str:
        # Validation only — actual splitting happens in middleware setup
        if not v.strip():
            raise ValueError("cors_allowed_origins must not be empty")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    # ── Photo storage ────────────────────────────────────
    photo_storage_dir: str = str(BASE_DIR / "storage" / "photos")
    photo_max_size_bytes: int = 10 * 1024 * 1024  # 10 MB
    photo_max_per_profile: int = 6

    # ── Signed URLs ──────────────────────────────────────
    signed_url_secret: str = "CHANGE-ME-SIGNED-URL-SECRET"
    signed_url_expire_seconds: int = 3600  # 1 hour

    # ── Rate Limiting ────────────────────────────────────
    # LEARNING NOTE: In production, these counters would live in Redis
    # (INCR + EXPIRE, ~0.1ms per op vs ~2-5ms for a Postgres COUNT query).
    # We use Postgres here deliberately to understand why Redis exists.
    rate_limit_auth_per_minute: int = 10  # Per-IP on auth endpoints
    daily_swipe_limit: int = 100
    daily_super_like_limit: int = 1

    # ── Security Headers ─────────────────────────────────
    hsts_max_age: int = 63072000  # 2 years, per OWASP recommendation


def get_settings() -> Settings:
    """Factory for settings singleton. Called once at startup."""
    return Settings()
