#!/usr/bin/env bash
# Run the degenOS terminal extract on a preview port.
#   ./terminal/run_preview.sh                 # fixture mode on 127.0.0.1:8794
#   ./terminal/run_preview.sh 8795            # another port
#   DEGENOS_MODE=free ./terminal/run_preview.sh 8796
#   DEGENOS_HOST=0.0.0.0 ./terminal/run_preview.sh 8794   # listen beyond localhost (behind your own proxy)
# Needs only python3 (3.10+). No packages, no keys, no .env.
set -euo pipefail
PORT="${1:-${DEGENOS_PORT:-8794}}"
HOST="${DEGENOS_HOST:-127.0.0.1}"
MODE="${DEGENOS_MODE:-fixture}"
case "$PORT" in
  8790|8791) echo "refusing port $PORT: reserved for production on the demo host; use 8794-8798" >&2; exit 2 ;;
esac
if ! [[ "$PORT" =~ ^[0-9]+$ ]]; then echo "port must be a number" >&2; exit 2; fi
case "$MODE" in fixture|free) ;; *) echo "DEGENOS_MODE must be fixture or free" >&2; exit 2 ;; esac
cd "$(dirname "$0")"
exec python3 server.py --host "$HOST" --port "$PORT" --mode "$MODE"
