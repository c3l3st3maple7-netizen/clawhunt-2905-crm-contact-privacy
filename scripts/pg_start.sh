#!/bin/sh
# Start the throwaway PostgreSQL 16 cluster this ticket's QA runs against.
#
#   PG_BASE  directory that holds data/ and sock/ (default /tmp/pgc2905)
#   PG_PORT  TCP port (default 55810)
#   PG_TEMPLATE  optional already-initialised data directory to clone (saves an initdb when
#                the machine has one; a plain `initdb` is used otherwise)
set -eu
cd "$(dirname "$0")/.."

BASE=${PG_BASE:-/tmp/pgc2905}
PORT=${PG_PORT:-55810}
DB=${PG_DB:-qa_2905}
DB_USER=${PG_USER:-postgres}
PASS=${PG_PASSWORD:-poc_local_pw}

if [ -z "${PG_BIN:-}" ]; then
  if command -v pg_config >/dev/null 2>&1; then
    PG_BIN=$(pg_config --bindir)
    PG_LIB=$(pg_config --libdir)
  else
    PG_BIN=/workspace/bounty-work/.pg16/root/bin
    PG_LIB=/workspace/bounty-work/.pg16/root/lib
  fi
fi
export LD_LIBRARY_PATH="$PG_LIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

mkdir -p "$BASE/sock"
if "$PG_BIN/pg_ctl" -D "$BASE/data" status >/dev/null 2>&1; then
  echo "postgres: already running on port $PORT"
else
  # A leftover postmaster.pid means the previous run was killed instead of stopped. Replaying
  # that WAL is slower than cloning the template, so the throwaway cluster is rebuilt.
  if { [ ! -s "$BASE/data/PG_VERSION" ] || [ -f "$BASE/data/postmaster.pid" ]; } \
     && [ -n "${PG_TEMPLATE:-}" ] && [ -s "$PG_TEMPLATE/PG_VERSION" ]; then
    rm -rf "$BASE/data"
    mkdir -p "$BASE/data"
    cp -a "$PG_TEMPLATE/." "$BASE/data/"
    chmod -R go-rwx "$BASE/data"
  elif [ ! -s "$BASE/data/PG_VERSION" ]; then
    rm -rf "$BASE/data"
    mkdir -p "$BASE/data"
    "$PG_BIN/initdb" -D "$BASE/data" -U "$DB_USER" --auth-local=trust \
      --auth-host=scram-sha-256 -E UTF8 --locale=C >/dev/null
  fi
  chmod 700 "$BASE/data"
  rm -f "$BASE/data/postmaster.pid"
  cat > "$BASE/data/pg_hba.conf" <<'HBA'
local   all             all                                     trust
host    all             all             127.0.0.1/32            trust
host    all             all             ::1/128                 trust
HBA
  # Durability is off on purpose: this cluster only lives for one test run, and a smaller WAL
  # keeps the slowest part of the loop (startup) short.
  "$PG_BIN/pg_ctl" -D "$BASE/data" -o "-p $PORT -k $BASE/sock -c listen_addresses=127.0.0.1 \
    -c fsync=off -c full_page_writes=off -c wal_level=minimal -c synchronous_commit=off \
    -c max_wal_senders=0 -c autovacuum=off -c max_wal_size=128MB \
    -c max_connections=100 -c password_encryption=scram-sha-256" \
    -l "$BASE/server.log" -w -t 180 start >/dev/null
fi

python3 - "$PORT" "$DB_USER" "$PASS" "$DB" <<'PY'
import sys

import psycopg
from psycopg import sql

port, user, password, db = sys.argv[1:5]
with psycopg.connect(host="127.0.0.1", port=port, user=user, dbname="postgres", autocommit=True) as conn:
    conn.execute(sql.SQL("ALTER ROLE {} WITH PASSWORD {}").format(sql.Identifier(user), sql.Literal(password)))
    if not conn.execute("select 1 from pg_database where datname = %s", (db,)).fetchone():
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db)))
PY

# From now on TCP connections must prove they know the password (SCRAM), which is what the
# DSN in DATABASE_URL does; only the local socket stays trust.
cat > "$BASE/data/pg_hba.conf" <<'HBA'
local   all             all                                     trust
host    all             all             127.0.0.1/32            scram-sha-256
host    all             all             ::1/128                 scram-sha-256
HBA
python3 - "$PORT" "$DB_USER" <<'PY'
import sys

import psycopg

port, user = sys.argv[1:3]
with psycopg.connect(host="127.0.0.1", port=port, user=user, dbname="postgres", autocommit=True) as conn:
    conn.execute("SELECT pg_reload_conf()")
PY

python3 - "$PORT" "$DB_USER" "$PASS" "$DB" <<'PY'
import sys

import psycopg

port, user, password, db = sys.argv[1:5]
with psycopg.connect(host="127.0.0.1", port=port, user=user, password=password, dbname=db) as conn:
    print("postgres:", conn.execute("select version()").fetchone()[0])
PY
