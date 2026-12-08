#!/usr/bin/env bash
# SAO 프로토타입 실행 스크립트
set -euo pipefail
cd "$(dirname "$0")"

export SAO_DB="${SAO_DB:-./sao_board.db}"
export SAO_MANIFEST="${SAO_MANIFEST:-./agents.yaml}"
export SAO_WEB_DIR="${SAO_WEB_DIR:-./web}"
export SAO_HOST="${SAO_HOST:-127.0.0.1}"
export SAO_PORT="${SAO_PORT:-8848}"

echo "→ SAO Conductor  http://${SAO_HOST}:${SAO_PORT}"
exec python3 -m uvicorn sao.server:app --host "${SAO_HOST}" --port "${SAO_PORT}" "${@:-}"
