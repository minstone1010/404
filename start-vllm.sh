#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
export PATH="$HOME/.venvs/voc-vllm/bin:$PATH"
exec "$HOME/.venvs/voc-vllm/bin/python" -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen3-8B --served-model-name Qwen/Qwen3-8B --host 127.0.0.1 --port 8001 --dtype bfloat16 \
  --gpu-memory-utilization "${VOC_VLLM_MEMORY:-0.49}" --max-model-len 16384 \
  --max-num-seqs 16 --max-num-batched-tokens 8192 --enable-prefix-caching \
  --generation-config vllm --structured-outputs-config '{"backend":"xgrammar"}' \
  --disable-uvicorn-access-log --no-enable-log-requests
