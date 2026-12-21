#!/usr/bin/env bash
# Read-only environment inspection for Phase 1. Never modifies the system.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "== OS =="; . /etc/os-release; echo "$PRETTY_NAME ($VERSION_CODENAME)"; uname -a
echo "== Desktop =="; echo "session=${XDG_SESSION_TYPE:-?} display=${DISPLAY:-?} wayland=${WAYLAND_DISPLAY:-?}"; gnome-shell --version 2>/dev/null || true
echo "== CPU =="; lscpu | grep -E 'Model name|^CPU\(s\)|Thread|Core' || true
echo "== NVIDIA =="; nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used,compute_cap --format=csv 2>&1 || echo "nvidia-smi unavailable"
nvidia-smi --query-gpu=memory.total,memory.free,memory.used --format=csv,noheader 2>/dev/null || true
echo "== System CUDA toolkit (expected: none) =="; command -v nvcc || echo "no system nvcc"; ls -d /usr/local/cuda* 2>/dev/null || echo "no /usr/local/cuda*"
echo "== Local CUDA toolkit =="; ls -d "$ROOT/tools/cuda-13.5.0" 2>/dev/null && "$ROOT/tools/cuda-13.5.0/bin/nvcc" --version 2>/dev/null | tail -2 || echo "not assembled"
echo "== Memory =="; free -h
echo "== Disk =="; df -h "$ROOT" | tail -1
echo "== Python =="; "$ROOT/venv/bin/python" --version 2>&1; "$ROOT/venv/bin/pip" list 2>/dev/null | grep -Ei 'pillow|numpy|requests' || true; echo "system python: $(/usr/bin/python3 --version 2>&1)"
echo "== llama.cpp build =="; if [[ -x "$ROOT/build/bin/llama-server" ]]; then
  LD_LIBRARY_PATH="$ROOT/tools/cuda-13.5.0/targets/x86_64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$ROOT/build/bin/llama-server" --version 2>&1 | head -3
else echo "llama-server not built yet"; fi
echo "== Models =="; ls -lh "$ROOT/models" 2>/dev/null || echo "no models dir"
echo "== Server process =="; if [[ -f "$ROOT/logs/server.pid" ]] && kill -0 "$(cat "$ROOT/logs/server.pid")" 2>/dev/null; then echo "running pid=$(cat "$ROOT/logs/server.pid")"; else echo "not running"; fi
