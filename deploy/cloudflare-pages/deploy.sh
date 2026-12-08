#!/usr/bin/env bash
# Cloudflare Pages 1-커맨드 배포 (로컬에서 직접 실행할 때)
set -euo pipefail
cd "$(dirname "$0")"

: "${CLOUDFLARE_API_TOKEN:?CLOUDFLARE_API_TOKEN 을 export 하세요}"
: "${CLOUDFLARE_ACCOUNT_ID:?CLOUDFLARE_ACCOUNT_ID 을 export 하세요}"

PROJECT="${CF_PAGES_PROJECT:-sao-conductor}"
API_BASE="${SAO_API_BASE:-}"

echo "→ 정적 사이트 준비"
rm -rf _site && mkdir -p _site
cp -r ../../prototype/web/. _site/
printf 'window.SAO_CONFIG = { apiBase: "%s" };\n' "$API_BASE" > _site/config.js

echo "→ Cloudflare Pages 배포 (${PROJECT})"
npx --yes wrangler@3 pages deploy _site --project-name "$PROJECT" --branch=main

echo
echo "완료: https://${PROJECT}.pages.dev"
echo "백엔드 주소가 다르면 SAO_API_BASE 환경변수로 지정하세요."
