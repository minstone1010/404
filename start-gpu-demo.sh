#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -z "${VOC_VENV:-}" && -x "$PWD/.venv-gpu/bin/python" ]]; then
  export VOC_VENV="$PWD/.venv-gpu"
fi
export VOC_VENV="${VOC_VENV:-$PWD/.venv}"
export VOC_MASKING_MODE=local
export VOC_MASKING_DEVICE="${VOC_MASKING_DEVICE:-cuda:0}"
export VOC_GPU_BATCH="${VOC_GPU_BATCH:-128}"
export MINILM_DEVICE="${MINILM_DEVICE:-$VOC_MASKING_DEVICE}"
"$VOC_VENV/bin/python" - <<'PY'
import os
import torch

device = torch.device(os.environ["VOC_MASKING_DEVICE"])
if device.type != "cuda" or not torch.cuda.is_available():
    raise SystemExit("GPU 실행 중단: NVIDIA GPU와 CUDA 지원 PyTorch가 필요합니다.")
torch.empty(1, device=device)
print("BERT GPU:", torch.cuda.get_device_name(device))
PY
"$VOC_VENV/bin/python" masking/setup_weights.py --check-only
exec ./start-demo.sh
