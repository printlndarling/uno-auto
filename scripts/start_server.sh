#!/usr/bin/env bash
# Start/stop the pinned llama.cpp llama-server (Qwen3-VL-4B-Instruct + FP16 mmproj).
# Phase 1 only: inference server bound to localhost. No automation/clicking.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CUDA_HOME="${CUDA_HOME:-$ROOT/tools/cuda-13.5.0}"
BIN="$ROOT/build/bin/llama-server"
MODEL="${MODEL:-$ROOT/models/Qwen3VL-4B-Instruct-Q4_K_M.gguf}"
MMPROJ="${MMPROJ:-$ROOT/models/mmproj-Qwen3VL-4B-Instruct-F16.gguf}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
NGL="${NGL:-99}"
CTX="${CTX:-4096}"
THREADS="${THREADS:-8}"
LV="${LV:-4}"
LOG="${LOG:-$ROOT/logs/server.log}"
PIDFILE="${PIDFILE:-$ROOT/logs/server.pid}"
ALIAS="qwen3-vl-4b-instruct-q4_k_m"

# Runtime libs come only from the locally assembled CUDA 13.5 toolkit.
export LD_LIBRARY_PATH="$CUDA_HOME/targets/x86_64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

for f in "$BIN" "$MODEL" "$MMPROJ"; do
  [[ -e "$f" ]] || { echo "missing: $f" >&2; exit 1; }
done

health() { curl -sS --noproxy '*' --max-time 3 "http://$HOST:$PORT/health" 2>/dev/null; }

cmd="${1:-start}"
case "$cmd" in
  fg)
    # Optional: CACHE_RAM=0 (or a MiB budget) overrides llama-server's upstream
    # host prompt-cache limit (--cache-ram, default 8192 MiB). The long-running
    # server fills that cache in anonymous RAM; see README/ENVIRONMENT memory notes.
    EXTRA=()
    if [[ -n "${CACHE_RAM:-}" ]]; then EXTRA=(--cache-ram "$CACHE_RAM"); fi
    exec "$BIN" -m "$MODEL" --mmproj "$MMPROJ" --alias "$ALIAS" \
      --host "$HOST" --port "$PORT" -ngl "$NGL" -c "$CTX" -t "$THREADS" -np 1 -lv "$LV" \
      "${EXTRA[@]}" "${@:2}"
    ;;
  start)
    if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
      echo "server already running pid=$(cat "$PIDFILE")"; exit 0
    fi
    mkdir -p "$(dirname "$LOG")"
    : > "$LOG"
    nohup "$0" fg > "$LOG" 2>&1 &
    echo $! > "$PIDFILE"
    echo "starting pid=$! (log: $LOG)"
    for i in $(seq 1 180); do
      if ! kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
        echo "server exited during startup; see $LOG" >&2; tail -40 "$LOG" >&2; exit 1
      fi
      st="$(health || true)"
      if echo "$st" | grep -q '"ok"'; then
        echo "ready: $st"; exit 0
      fi
      sleep 1
    done
    echo "timeout waiting for /health" >&2; tail -40 "$LOG" >&2; exit 1
    ;;
  stop)
    if [[ -f "$PIDFILE" ]]; then
      pid="$(cat "$PIDFILE")"
      if kill -0 "$pid" 2>/dev/null; then kill "$pid"; echo "stopped pid=$pid"; else echo "not running"; fi
      rm -f "$PIDFILE"
    else
      echo "no pidfile"
    fi
    ;;
  status)
    health && echo || echo "not ready"
    ;;
  *)
    echo "usage: $0 {start|stop|status|fg}" >&2; exit 2;;
esac
