#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export VOC_PUBLIC_DEMO=1
exec ./start-web.sh
