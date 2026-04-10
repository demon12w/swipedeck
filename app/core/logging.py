"""
Structured logging with structlog.

- JSON output for machine parsing
- Request-scoped correlation ID
- PII redaction processor (password, token, authorization, email, lat, lng)

Ref: https://www.structlog.org/en/stable/
"""

import logging
import sys

import structlog

# Fields that must NEVER appear in logs — PII and secrets
_REDACTED_FIELDS = frozenset({
    "password",
    "token",
    "authorization",
    "email",
    "lat",
    "lng",
    "latitude",
    "longitude",
    "refresh_token",
    "access_token",
    "secret",
    "jwt_secret_key",
    "signed_url_secret",
})

_REDACTED = "[REDACTED]"


def _redact_processor(
    logger: structlog.types.WrappedLogger,
    method_name: str,
    event_dict: structlog.types.EventDict,
) -> structlog.types.EventDict:
    """Strip sensitive fields from log records before they hit the sink."""
    for key in list(event_dict.keys()):
        if key.lower() in _REDACTED_FIELDS:
            event_dict[key] = _REDACTED
    return event_dict


def setup_logging(*, json_output: bool = True, log_level: str = "INFO") -> None:
    """
    Configure structlog + stdlib logging once at app startup.

    Args:
        json_output: True for production (JSON lines), False for dev (colored console).
        log_level: Root log level.
    """
    # Shared processors for both structlog and stdlib
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        _redact_processor,
    ]

    if json_output:
        renderer: structlog.types.Processor = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.AsyncBoundLogger,
        cache_logger_on_first_use=True,
    )

    # Route stdlib logging (uvicorn, sqlalchemy, etc.) through structlog
    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(log_level)

    # Quiet down noisy loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
