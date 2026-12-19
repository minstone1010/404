#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export PATH="$HOME/node-v22.16.0-linux-x64/bin:${VOC_VENV:-$PWD/.venv}/bin:$PATH"
port="${PORT:-5173}"
export VOC_DATA_DIR="${VOC_DATA_DIR:-$PWD/var/first-run}"
export VOC_ENABLE_MAIL=0 OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
if [[ -d "$HOME/voc-minilm" ]]; then
  export MINILM_MODEL="${MINILM_MODEL:-$HOME/voc-minilm}"
fi
mkdir -p var "$HOME/.config/korail-voc"
token_file="$HOME/.config/korail-voc/review-token"
if [[ "${VOC_PUBLIC_DEMO:-0}" == 1 ]]; then
  unset VOC_REVIEW_TOKEN
  export VOC_DATA_DIR="$PWD/var/public-demo"
elif [[ -z "${VOC_REVIEW_TOKEN:-}" ]]; then
  if [[ ! -s "$token_file" ]]; then
    python -c 'import secrets; print(secrets.token_urlsafe(32))' > "$token_file"
  fi
  VOC_REVIEW_TOKEN=$(cat "$token_file")
  export VOC_REVIEW_TOKEN
fi
python -c 'import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("0.0.0.0",int(sys.argv[1])))' "$port"
npm run build
nohup setsid python -m uvicorn backend.web:app --host 0.0.0.0 --port "$port" >"var/web-$port.log" 2>&1 </dev/null &
pid=$!
for _ in {1..40}; do
  if ! kill -0 "$pid" 2>/dev/null; then break; fi
  if curl -fsS "http://127.0.0.1:$port/api/health" >/dev/null 2>&1; then
    echo "$pid" >"var/web-$port.pid"
    echo "웹 서버 실행 완료 (port $port, PID $pid)"
    if [[ "${VOC_WAIT:-0}" == 1 ]]; then wait "$pid"; fi
    exit 0
  fi
  sleep 0.5
done
tail -20 "var/web-$port.log"
exit 1
