"""Fixtures: migrations, a seeded org pair, and the API client."""

from __future__ import annotations

import contextlib
import os
import pathlib
from collections.abc import Iterator

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from alembic import command

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The suite talks to a throwaway PostgreSQL 16 cluster (scripts/pg_start.sh). CI exports the
# real DSN; locally the default points at the cluster that script starts.
os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://postgres:poc_local_pw@127.0.0.1:55810/qa_2905"
)

from crm.db import Base, get_engine, get_session_factory  # noqa: E402
from crm.main import create_app  # noqa: E402
from tests.support import USERS, seed  # noqa: E402


def alembic_config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    return config


@pytest.fixture(scope="session", autouse=True)
def migrated_schema() -> Iterator[None]:
    """Build the schema with Alembic only, so a broken migration fails the suite."""
    config = alembic_config()
    with contextlib.suppress(Exception):
        # A fresh database has nothing to undo; a crashed run may have left a partial schema.
        command.downgrade(config, "base")
    Base.metadata.drop_all(get_engine())
    command.upgrade(config, "head")
    yield
    command.downgrade(config, "base")


@pytest.fixture()
def session() -> Iterator[Session]:
    db = get_session_factory()()
    seed(db)
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def client(session: Session) -> Iterator[TestClient]:
    """An API client on a freshly seeded database (one seed per test)."""
    with TestClient(create_app(USERS)) as test_client:
        yield test_client


@pytest.fixture()
def unauthenticated_client() -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client
