#!/usr/bin/env bash
# Phase 1 resource sampler: records GPU memory used (nvidia-smi, MiB) and the
# llama-server resident set size (kB) every 0.25 s while a benchmark runs.
# Usage: scripts/sample_resources.sh [OUT_LOG] [INTERVAL_S] [DURATION_S]
#   DURATION_S=0 samples until the process is stopped (Ctrl-C / kill).
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/logs/mem_sampler.log}"
INTERVAL="${2:-0.25}"
DURATION="${3:-0}"
PIDFILE="$ROOT/logs/server.pid"
SERVER_PID="$(cat "$PIDFILE" 2>/dev/null || true)"
echo "$$" > "$ROOT/logs/mem_sampler.pid"
: > "$OUT"
START=$(date +%s.%N)
while true; do
  TS=$(date +%s.%N)
  GPU=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
  RSS=""
  if [ -n "$SERVER_PID" ] && [ -r "/proc/$SERVER_PID/status" ]; then
    RSS=$(awk '/^VmRSS:/{print $2}' "/proc/$SERVER_PID/status" 2>/dev/null || true)
  fi
  echo "$TS ${GPU:-NA} ${RSS:-NA}" >> "$OUT"
  if [ "$DURATION" != "0" ]; then
    NOW=$(date +%s.%N)
    awk -v a="$START" -v b="$NOW" -v d="$DURATION" 'BEGIN{exit !((b-a)>=d)}' && break
  fi
  sleep "$INTERVAL"
done
