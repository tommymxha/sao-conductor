# Cloudflare Pages 배포 (대시보드)

Cloudflare Pages 에는 **정적 대시보드만** 올라갑니다. 백엔드(FastAPI + SQLite + 디스패처 루프)는
Workers/Pages 런타임에서 실행할 수 없으므로 별도 호스팅(PC · VPS · Fly · Railway 등)에 둡니다.

```text
브라우저 ──▶ Cloudflare Pages (정적 대시보드)  ──apiBase 설정──▶  백엔드 API (FastAPI)
                 ↑ GitHub Actions 이 main 푸시 시 자동 배포                        │
                                                                              └▶ Kanban 보드(SQLite)
```

---

## 방법 A — GitHub Actions 자동 배포 (권장)

추가한 워크플로 [`.github/workflows/deploy-pages.yml`](../../.github/workflows/deploy-pages.yml) 가
main 브랜치 푸시마다 대시보드를 자동 배포합니다.

### 1) GitHub 저장소 Secret 등록

저장소 → **Settings → Secrets and variables → Actions → New repository secret** 에 3개 등록:

| Secret 이름 | 값 | 설명 |
|---|---|---|
| `CLOUDFLARE_API_TOKEN` | Cloudflare API 토큰 | Pages Edit 권한 |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare Account ID | 대시보드 우측 하단에서 확인 |
| `SAO_API_BASE` | 백엔드 공개 주소 | 예: `https://sao.example.com` (비우면 동일 출처) |

### 2) Cloudflare API 토큰 발급

1. Cloudflare 대시보드 → **My Profile → API Tokens → Create Token**
2. 템플릿: **Cloudflare Pages — Edit** (또는 Custom Token → Account / Pages Edit)
3. Resources: 대상 Account 선택
4. 발급 토큰을 복사해 위 Secret 에 등록 (다시 볼 수 없습니다)

### 3) Pages 프로젝트 생성

Cloudflare 대시보드 → **Workers & Pages → Create → Pages → Upload assets** 로 프로젝트를 만들거나,
첫 워크플로 실행 시 wrangler 가 자동 생성합니다. 프로젝트 이름은 `sao-conductor` 로 맞추세요.

### 4) 워크플로 실행 확인

Actions 탭에서 "Deploy dashboard to Cloudflare Pages" 실행 → Pages 배포 주소 확인.
배포 후 `https://sao-conductor.pages.dev` 에서 대시보드가 열리고, GitHub Secret `SAO_API_BASE`
로 설정한 백엔드에 요청이 전달됩니다.

---

## 방법 B — 로컬 1-커맨드 배포

```bash
export CLOUDFLARE_API_TOKEN=xxxx
export CLOUDFLARE_ACCOUNT_ID=yyyy
export SAO_API_BASE="https://your-backend.example.com"   # 백엔드 주소

cd deploy/cloudflare-pages
./deploy.sh
```

또는 직접:

```bash
npx --yes wrangler@3 pages deploy ../../prototype/web --project-name sao-conductor --branch=main
```

---

## 백엔드 준비 (배포 전에)

```bash
# 백엔드를 실제로 띄울 호스트에서
cd prototype
SAO_CORS_ORIGINS="https://sao-conductor.pages.dev" ./run.sh
# 또는
docker compose up -d --build
```

```bash
curl http://<backend>/api/health     # {"status":"ok",...}
```

---

## 확인 체크리스트

- [ ] `https://sao-conductor.pages.dev` 에 대시보드가 열림
- [ ] 브라우저 콘솔에 CORS 오류가 없음
- [ ] [새 실행] 버튼으로 태스크가 생성되고 보드에 카드가 뜸
- [ ] 진행률 바와 이벤트 스트림이 실시간 갱신됨 (SSE)
- [ ] 백엔드 로그에 `GET /api/runs 200` 이 보임

## 주의사항

| 항목 | 내용 |
|---|---|
| SSE | 백엔드가 nginx/Caddy 뒤라면 `proxy_buffering off;` 필요. 없으면 진행률이 갱신되지 않습니다. |
| CORS | 백엔드에 `SAO_CORS_ORIGINS=https://sao-conductor.pages.dev` 설정 (현재 프로토타입에 CORS 미들웨어 포함) |
| HTTPS | Pages 는 HTTPS 강제. 백엔드는 HTTPS 권장 (mixed content 차단) |
| 비용 | Cloudflare 는 정적 호스팅만 담당 → API 비용은 백엔드 호스팅에서 발생 |
| Pages 한계 | 정적 파일만 제공. `/api/*` 를 Pages 에 물리면 404 → 반드시 `apiBase` 로 백엔드를 가리켜야 합니다. |
