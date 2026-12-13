#!/bin/sh
# The gate this ticket is accepted on: migrations on a real PostgreSQL 16, then ruff, mypy, pytest.
set -eu
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}

if [ "${SKIP_PG:-0}" != "1" ]; then
  sh scripts/pg_start.sh
  trap 'sh scripts/pg_stop.sh >/dev/null 2>&1 || true' EXIT INT TERM
fi
export DATABASE_URL=${DATABASE_URL:-postgresql+psycopg://postgres:poc_local_pw@127.0.0.1:${PG_PORT:-55810}/${PG_DB:-qa_2905}}

"$PY" -m alembic upgrade head
"$PY" -m alembic check
"$PY" -m ruff check --force-exclude crm tests alembic
"$PY" -m mypy crm tests
"$PY" -m pytest "$@"
