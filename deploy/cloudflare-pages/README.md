# Cloudflare Pages 배포 (대시보드)

Cloudflare Pages 에는 **정적 대시보드만** 올라갑니다. 백엔드(FastAPI + SQLite + 디스패처 루프)는
Workers/Pages 런타임에서 실행할 수 없으므로 별도 호스팅(PC · VPS · Fly · Railway 등)에 둡니다.

```text
브라우저 ──▶ Cloudflare Pages (정적 대시보드) ──apiBase 설정──▶ 백엔드 API (FastAPI)
                 ▲                                          │
                 └ GitHub Actions 가 main 푸시 시 자동 배포   └▶ Kanban 보드(SQLite)
```

---

## 준비물

| 항목 | 값 |
|---|---|
| Cloudflare API 토큰 | 대시보드 → My Profile → API Tokens → Create Template → **Cloudflare Pages — Edit** |
| Cloudflare Account ID | 대시보드 우측 하단 "Account ID" |
| Pages 프로젝트 이름 | `sao-conductor` (첫 배포 시 자동 생성) |

> 발급한 토큰은 **다시 볼 수 없습니다.** 아래 방법 A 또는 B 중 하나를 고르세요.

---

## 방법 A — GitHub Actions 자동 배포 (권장)

저장소에 [`deploy-pages.yml`](deploy-pages.yml) 워크플로가 준비되어 있습니다.
이 저장소를 만든 GitHub App 토큰에는 `.github/workflows` 쓰기 권한이 없어
(403 Resource not accessible by integration) 자동 등록이 불가능했습니다.
따라서 **1회만 수동 등록**하면 이후 main 푸시마다 자동 배포됩니다.

### A-1. 워크플로 등록 (1회)

GitHub 저장소 → **Add file → New file** →
경로에 `.github/workflows/deploy-pages.yml` 입력 →
본문은 [`deploy-pages.yml`](deploy-pages.yml) 파일 전체 복사 →
**Commit changes** (directly to `main`)

### A-2. 저장소 Secret 3개 등록

**Settings → Secrets and variables → Actions → New repository secret**

| Secret 이름 | 값 |
|---|---|
| `CLOUDFLARE_API_TOKEN` | 발급한 API 토큰 |
| `CLOUDFLARE_ACCOUNT_ID` | Account ID |
| `SAO_API_BASE` | 백엔드 공개 주소 (예: `https://sao.example.com`, 비우면 동일 출처) |

### A-3. 실행

Actions 탭 → "Deploy dashboard to Cloudflare Pages" → **Run workflow**
({main} 푸시 시 자동 실행도 됩니다)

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
| CORS | 백엔드에 `SAO_CORS_ORIGINS=https://sao-conductor.pages.dev` 설정 (프로토타입에 CORS 미들웨어 포함) |
| HTTPS | Pages 는 HTTPS 강제. 백엔드는 HTTPS 권장 (mixed content 차단) |
| 비용 | Cloudflare 는 정적 호스팅만 담당 → API 비용은 백엔드 호스팅에서 발생 |
| Pages 한계 | 정적 파일만 제공. `/api/*` 를 Pages 에 물리면 404 → 반드시 `apiBase` 로 백엔드를 가리켜야 합니다. |
| 백엔드 최소 사양 | 1 vCPU / 1GB 도 충분 (CPU 2.9ms/태스크, RSS 56MB). 동시 태스크는 업스트림 쿼터가 결정 |
