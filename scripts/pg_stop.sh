#!/bin/sh
# Stop the throwaway PostgreSQL 16 cluster started by scripts/pg_start.sh.
set -eu
cd "$(dirname "$0")/.."

BASE=${PG_BASE:-/tmp/pgc2905}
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

if "$PG_BIN/pg_ctl" -D "$BASE/data" status >/dev/null 2>&1; then
  "$PG_BIN/pg_ctl" -D "$BASE/data" -m fast -w stop >/dev/null
  echo "postgres: stopped"
else
  echo "postgres: not running"
fi
