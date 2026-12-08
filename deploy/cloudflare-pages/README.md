# Cloudflare Pages 배포 (대시보드)

Cloudflare Pages 에는 **정적 대시보드만** 올라갑니다. 백엔드(FastAPI + SQLite + 디스패처 루프)는
Workers/Pages 런타임에서 실행할 수 없으므로 별도 호스팅(PC · VPS · Fly · Railway 등)에 둡니다.

## 1) 백엔드 먼저 준비

```bash
# 백엔드를 실제로 띄울 호스트에서
cd prototype
SAO_CORS_ORIGINS="https://sao-conductor.pages.dev" ./run.sh
# 또는 Docker
docker compose up -d --build
```

```bash
# 확인
curl http://<backend>/api/health
```

## 2) Cloudflare API 토큰 발급

1. Cloudflare 대시보드 → **My Profile → API Tokens → Create Token**
2. 템플릿: **Cloudflare Pages — Edit** (또는 Custom Token 에서 Account/Pages Edit 권한)
3. Resources: 해당 Account 선택
4. 발급된 토큰을 저장해 둡니다 (다시 볼 수 없습니다)

## 3) Pages 프로젝트 생성 + 배포

```bash
npm i -g wrangler
export CLOUDFLARE_API_TOKEN=xxxx
export CLOUDFLARE_ACCOUNT_ID=yyyy

# 콘솔에서 미리 Pages 프로젝트를 만들어 두었거나, 아래 명령이 자동 생성합니다
cd deploy/cloudflare-pages
npx wrangler pages deploy ../../prototype/web --project-name sao-conductor --branch=main
```

발급 주소: **https://sao-conductor.pages.dev**

## 4) 백엔드 주소 연결 (필수)

Pages 는 정적 파일만 서빙하므로 `config.js` 의 `apiBase` 를 백엔드 주소로 바꿔야 합니다.

```bash
cp deploy/cloudflare-pages/config.js.template prototype/web/config.js
# prototype/web/config.js 의 apiBase 를 실제 백엔드 주소로 수정
```

그 후 `prototype/web` 폴더를 다시 배포합니다.

## 5) 확인 체크리스트

- [ ] `https://sao-conductor.pages.dev` 에 대시보드가 열림
- [ ] 브라우저 콘솔에 CORS 오류가 없음
- [ ] [새 실행] 버튼으로 태스크가 생성되고 보드에 카드가 뜸
- [ ] 진행률 바와 이벤트 스트림이 실시간 갱신됨 (SSE)
- [ ] 백엔드 로그에 `GET /api/runs 200` 이 보임

## 주의사항

| 항목 | 내용 |
|---|---|
| SSE | 백엔드가 nginx/Caddy 뒤라면 `proxy_buffering off;` 필요. 없으면 진행률이 갱신되지 않습니다. |
| CORS | 백엔드에 `SAO_CORS_ORIGINS=https://sao-conductor.pages.dev` 설정 |
| HTTPS | Pages 는 HTTPS 강제. 백엔드는 HTTPS 를 권장 (mixed content 차단) |
| 백엔드 비용 | Cloudflare 는 대시보드 정적 호스팅만 담당하므로 API 비용은 백엔드 호스팅에서 발생 |
