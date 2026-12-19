#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p var
export QWEN_BASE_URL=http://127.0.0.1:8001/v1
export VOC_ANALYSIS_CONCURRENCY="${VOC_ANALYSIS_CONCURRENCY:-12}"
ready() {
  curl -fsS --max-time 4 "$QWEN_BASE_URL/models" 2>/dev/null | grep -q 'Qwen/Qwen3-8B'
}
if ! ready; then
  nohup setsid ./start-vllm.sh >var/vllm.log 2>&1 </dev/null &
  pid=$!
  echo "$pid" >var/vllm.pid
  for _ in {1..180}; do
    if ready; then break; fi
    kill -0 "$pid" 2>/dev/null || break
    sleep 2
  done
  if ! ready; then tail -20 var/vllm.log; exit 1; fi
fi
exec ./start-gpu-demo.sh
