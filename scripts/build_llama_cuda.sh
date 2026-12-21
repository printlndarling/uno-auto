#!/usr/bin/env bash
# Reproducible local build of llama.cpp with CUDA 13.5 for RTX 5060 (sm_120a).
# No sudo: CUDA comes from NVIDIA's official redistributable archives unpacked
# under tools/cuda-13.5.0. Nothing is installed system-wide.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
COMMIT="e2dd959dea2a65f86019e6e99ad0c593d58eded1"   # release b13409
TARBALL="tools/downloads/llama.cpp-e2dd959.tar.gz"
TARBALL_SHA="d054023680e69954b39a2a1967a8a5c5211a46587f62c22952a61be48c2bc0d3"
DL="tools/downloads"; ST="tools/staging"; CUDA="$ROOT/tools/cuda-13.5.0"
BASE="https://developer.download.nvidia.com/compute/cuda/redist"

# name|relative path|sha256  (from redistrib_13.5.0.json)
PARTS=(
"cuda_nvcc-linux-x86_64-13.5.37-archive.tar.xz|cuda_nvcc/linux-x86_64/cuda_nvcc-linux-x86_64-13.5.37-archive.tar.xz|ac41262734f3c62cd75a502081cfae093b03b846d7f9274d8b1eb41f83209b96"
"cuda_cudart-linux-x86_64-13.5.37-archive.tar.xz|cuda_cudart/linux-x86_64/cuda_cudart-linux-x86_64-13.5.37-archive.tar.xz|26ca1b8963ce1b73e0e77113c711730545cacaaee7233c0526477d96d4c621fe"
"cuda_crt-linux-x86_64-13.5.37-archive.tar.xz|cuda_crt/linux-x86_64/cuda_crt-linux-x86_64-13.5.37-archive.tar.xz|0df5c0ca27392152f370751c82b27ff1ab67661e4810cfc7248e2e03479c9ae0"
"cccl-linux-x86_64-13.3.5.0.6-archive.tar.xz|cccl/linux-x86_64/cccl-linux-x86_64-13.3.5.0.6-archive.tar.xz|5139f641e72df6b0c64ee9e68cabaeafa9a5e36a4b1f7d370a1dc0dac62dd72f"
"libcublas-linux-x86_64-13.10.0.20-archive.tar.xz|libcublas/linux-x86_64/libcublas-linux-x86_64-13.10.0.20-archive.tar.xz|6da2dd456733bc45235e344a6e6aab3e8f43fb775a835c5dc432f4a1fc9f93d2"
"libnvjitlink-linux-x86_64-13.5.37-archive.tar.xz|libnvjitlink/linux-x86_64/libnvjitlink-linux-x86_64-13.5.37-archive.tar.xz|0b864b178368f295f01d80a4744013833fe0a6beeb67e5390dcda1070dd91cdf"
"libnvvm-linux-x86_64-13.5.37-archive.tar.xz|libnvvm/linux-x86_64/libnvvm-linux-x86_64-13.5.37-archive.tar.xz|8dd4866e387f0ce2259e8dcc91bebdbb59f84c6d4505b3bba46ae91b9a11dd16"
"cuda_nvml_dev-linux-x86_64-13.5.37-archive.tar.xz|cuda_nvml_dev/linux-x86_64/cuda_nvml_dev-linux-x86_64-13.5.37-archive.tar.xz|ee538298c74e566b5bdcc1f5960adb1ef4735d7619f14b365740866543a62260"
)
mkdir -p "$DL" "$ST"
for entry in "${PARTS[@]}"; do
  IFS='|' read -r name rel sha <<< "$entry"
  if [[ ! -f "$DL/$name" ]] || [[ "$(sha256sum "$DL/$name" | awk '{print $1}')" != "$sha" ]]; then
    echo "[dl] $name"; curl -fsSL --retry 5 -C - -o "$DL/$name" "$BASE/$rel"
    [[ "$(sha256sum "$DL/$name" | awk '{print $1}')" == "$sha" ]] || { echo "SHA mismatch $name" >&2; exit 1; }
  fi
done

# Assemble CUDA 13.5 toolkit layout (targets/x86_64-linux style).
rm -rf "$CUDA" "$ST"; mkdir -p "$ST" "$CUDA"/{bin,nvvm,targets/x86_64-linux/include,targets/x86_64-linux/lib}
for f in "$DL"/cuda_nvcc-*.tar.xz "$DL"/cuda_cudart-*.tar.xz "$DL"/cuda_crt-*.tar.xz "$DL"/cccl-*.tar.xz "$DL"/libcublas-*.tar.xz "$DL"/libnvjitlink-*.tar.xz "$DL"/libnvvm-*.tar.xz "$DL"/cuda_nvml_dev-*.tar.xz; do
  d="$ST/$(basename "$f" | sed -E 's/-linux-x86_64.*//')"; mkdir -p "$d"; tar -xf "$f" -C "$d" --strip-components=1
done
INC="$CUDA/targets/x86_64-linux/include"; LIB="$CUDA/targets/x86_64-linux/lib"
cp -a "$ST/cuda_nvcc/bin/." "$CUDA/bin/"; cp -a "$ST/libnvvm/nvvm/." "$CUDA/nvvm/"
for d in cuda_cudart cuda_crt libcublas cccl libnvjitlink cuda_nvcc cuda_nvml_dev; do cp -a "$ST/$d/include/." "$INC/"; done
for d in cuda_cudart libcublas libnvjitlink cuda_nvml_dev; do cp -a "$ST/$d/lib/." "$LIB/"; done
ln -sfn targets/x86_64-linux/include "$CUDA/include"; ln -sfn targets/x86_64-linux/lib "$CUDA/lib64"; ln -sfn targets/x86_64-linux/lib "$CUDA/lib"
cat > "$CUDA/version.json" <<'JSON'
{"cuda":{"name":"CUDA SDK","version":"13.5.0"},"cuda_cccl":{"name":"CXX Core Compute Libraries","version":"13.3.5.0.6"},"cuda_crt":{"name":"CUDA CRT","version":"13.5.37"},"cuda_cudart":{"name":"CUDA Runtime (cudart)","version":"13.5.37"},"cuda_nvcc":{"name":"CUDA NVCC","version":"13.5.37"},"libcublas":{"name":"NVIDIA cuBLAS","version":"13.10.0.20"},"libnvjitlink":{"name":"NVIDIA nvJitLink","version":"13.5.37"},"libnvvm":{"name":"NVIDIA libnvvm","version":"13.5.37"}}
JSON

# llama.cpp source at the pinned commit.
if [[ ! -f "$TARBALL" ]]; then curl -fsSL --retry 5 -o "$TARBALL" "https://github.com/ggml-org/llama.cpp/archive/$COMMIT.tar.gz"; fi
[[ "$(sha256sum "$TARBALL" | awk '{print $1}')" == "$TARBALL_SHA" ]] || { echo "llama.cpp tarball SHA mismatch" >&2; exit 1; }
rm -rf llama.cpp build; mkdir llama.cpp; tar -xzf "$TARBALL" -C llama.cpp --strip-components=1

export CUDACXX="$CUDA/bin/nvcc"
cmake -S llama.cpp -B build -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON \
  -DCMAKE_CUDA_COMPILER="$CUDACXX" -DCUDAToolkit_ROOT="$CUDA" \
  -DCMAKE_CUDA_ARCHITECTURES=120 -DLLAMA_CURL=OFF -DGGML_NATIVE=ON \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON \
  -DCMAKE_EXE_LINKER_FLAGS="-L$LIB -Wl,-rpath,$LIB -Wl,--no-as-needed -lcudart -lcublas -lcublasLt -Wl,--as-needed"
cmake --build build --target llama-server llama-mtmd-cli -j "${JOBS:-6}"
echo "built: $(LD_LIBRARY_PATH=$LIB ./build/bin/llama-server --version 2>&1 | head -3)"
