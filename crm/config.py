"""Runtime configuration. Every value that may differ per deployment comes from the environment."""

from __future__ import annotations

import os


class ConfigurationError(RuntimeError):
    """Raised when a required environment value is missing or malformed."""


def database_url() -> str:
    """Return the PostgreSQL DSN.

    The project keeps no default DSN: a fallback in code would ship a working credential to
    every environment that forgot to set one, which is exactly how a production database
    ends up pointed at a developer's local cluster.
    """
    raw = os.environ.get("DATABASE_URL", "").strip()
    if not raw:
        raise ConfigurationError(
            "DATABASE_URL is required, e.g. "
            "postgresql+psycopg://postgres:poc_local_pw@127.0.0.1:55810/qa_2905"
        )
    if not raw.startswith(("postgresql+psycopg://", "postgresql://")):
        raise ConfigurationError("DATABASE_URL must be a PostgreSQL DSN (postgresql+psycopg://...)")
    return raw
