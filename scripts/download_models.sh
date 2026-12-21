#!/usr/bin/env bash
# Download Qwen3-VL-4B-Instruct GGUF (Q4_K_M) + FP16 mmproj and verify SHA256.
# Primary mirror: ModelScope (same LFS SHA256 as Hugging Face, verified 2026-12-17).
# Never overwrites an existing file that already matches its pinned hash.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/models"; mkdir -p "$OUT"
HF_REPO="Qwen/Qwen3-VL-4B-Instruct-GGUF"; HF_SHA="1cd86afb9a95c410a6038ab3b40d8b578c892266"
MS_REPO="Qwen/Qwen3-VL-4B-Instruct-GGUF"

check() { # name expected_sha256
  local f="$OUT/$1"
  [[ -f "$f" ]] || return 1
  [[ "$(sha256sum "$f" | awk '{print $1}')" == "$2" ]]
}
get() { # name expected_sha256
  local name="$1" sha="$2" f="$OUT/$1"
  if check "$name" "$sha"; then echo "[ok] $name already verified"; return 0; fi
  echo "[dl] $name"
  curl -fsSL --retry 5 --retry-delay 3 -C - -o "$f" \
    "https://modelscope.cn/models/$MS_REPO/resolve/master/$name" \
    || curl -fsSL --retry 5 --retry-delay 3 -C - -o "$f" \
    "https://huggingface.co/$HF_REPO/resolve/main/$name"
  if ! check "$name" "$sha"; then echo "SHA256 MISMATCH for $name" >&2; exit 1; fi
  echo "[verified] $name sha256=$sha"
}

get "Qwen3VL-4B-Instruct-Q4_K_M.gguf"        "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a"
get "mmproj-Qwen3VL-4B-Instruct-F16.gguf"    "256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331"
echo "Hugging Face repo commit: $HF_SHA"
