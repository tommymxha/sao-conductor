
# SAO Conductor

**멀티 에이전트 통합 오케스트레이션** — 영속 Kanban 보드 + No-Drop 정책 엔진 + 어댑터 런타임.

여러 AI 에이전트(Muse · Cue · ChatGPT · 로컬 CLI · MCP · 자체 운영 모델)를 하나의
**영속 작업 보드** 위에서 분해·배정·재라우팅하고, 진행 상황을 실시간으로 관측하는 헤드리스 서버.

> 코어명 SAO = SuperAgent Orchestrator · Python 3.11+ / FastAPI / SQLite(WAL) / SSE / Vanilla JS

---

## 핵심 관찰

에이전트를 "통합"하는 문제는 어렵지만, **통합된 상태 계층**을 만드는 문제는 쉽습니다.
에이전트는 어댑터로 갈아끼울 수 있지만, *작업의 상태와 이력*은 갈아끼울 수 없습니다.
그래서 이 프로젝트의 무게중심은 에이전트가 아니라 **Kanban 보드 + 디스패처 + 정책 엔진**입니다.

| 요구 | 설계 요지 | 상태 |
|---|---|---|
| ① 쉽게 연동 | 어댑터 사다리(T1 OpenAI호환 5~30분 → T2 CLI → T3 MCP → T4 네이티브 → T5 WebView 폴백) + 단일 계약 + 매니페스트 등록 | 구현(T1~T3) / T4 스캐폴드 |
| ② LLM API | OpenAI 호환 1계층 + Planner/Executor/Judge 3역할 분리 + 쿼터·비용 기반 라우팅 | 구현 |
| ③ 진행상황 | Hermes식 영속 Kanban(8상태) + 디스패처 틱 + kanban_* 도구 세트/CLI 이중 전면 + SSE | 구현 |
| ④ 서버 부하 | I/O bound 설계, CPU **2.91ms/태스크 실측**, 토큰버킷·차단기·TTL 완충 | 실측 |
| ⑤ 거부 무력화 | **No-Drop 정책 엔진** 6종(사용자 선택), 거부 시에도 작업이 사라지지 않음 | 구현 |

## 아키텍처

전체 다이어그램은 [`architecture.html`](architecture.html) 에서 열 수 있습니다(브라우저로 열면 SVG 렌더).

```text
┌───────────────────────────────────────────────────────────────────────┐
│ L5 Surface   대시보드(Kanban) · REST · SSE · CLI(sao board) · 알림     │
├───────────────────────────────────────────────────────────────────────┤
│ L4 Orchestration  Planner(LLM/규칙) · Router(에이전트 배정) ·           │
│                   PolicyEngine(No-Drop) · Synthesizer(합성)             │
├───────────────────────────────────────────────────────────────────────┤
│ L3 Task Board (SQLite WAL)  tasks · task_links · comments · events ·    │
│                   runs · quotas  ← 모든 계층의 단일 진실(SoT)          │
├───────────────────────────────────────────────────────────────────────┤
│ L2 Dispatcher  틱(기본 60s) → 회수 → 승격 → 원자적 claim → spawn →      │
│                   heartbeat → reap → circuit breaker                    │
├───────────────────────────────────────────────────────────────────────┤
│ L1 Adapter Runtime  openai_api · cli · mcp · native(스캐폴드) · mock     │
├───────────────────────────────────────────────────────────────────────┤
│ L0 Infra  계정 풀·쿼터 원장·토큰버킷(rpm/tpm)·프록시·시크릿·OTel         │
└───────────────────────────────────────────────────────────────────────┘
```

설계 문서: [`docs/SAO_설계서.md`](docs/SAO_설계서.md) (요구 5개 상세 설계 · 서버 부하 실측 · No-Drop 정책 · 로드맵)

## 빠른 시작

### Windows

```text
1) prototype 폴더를 PC에 복사 (예: C:\SAO)
2) run.bat 더블클릭  (Python 없으면 안내, 의존성 자동 설치)
3) Chrome/Edge로 http://127.0.0.1:8848 접속
4) 종료: 창에서 Ctrl+C
```

### Linux / macOS

```bash
cd prototype
pip install -r requirements.txt
./run.sh            # http://127.0.0.1:8848
python3 -m pytest tests/ -q    # 5 passed
```

### Docker (서버)

```bash
cd prototype
docker compose up -d --build
docker compose logs -f sao
```

기본 에이전트는 키가 필요 없는 mock 3종이라 **설치 직후 바로 동작**합니다.
실서비스 연동은 `prototype/agents.yaml` 에 에이전트를 추가하고

```bash
curl -X POST http://127.0.0.1:8848/api/agents/reload
```

하면 서버 재시작 없이 반영됩니다.

## 실행 형태

| 형태 | 방법 | 접속 주소 |
|---|---|---|
| Windows PC 로컬 | `run.bat` | http://127.0.0.1:8848 |
| 같은 네트워크 다른 기기 | `--host 0.0.0.0` | http://<PC IP>:8848 |
| Linux/macOS | `./run.sh` | http://127.0.0.1:8848 |
| **Cloudflare Pages(대시보드)** | [`deploy/cloudflare-pages`](deploy/cloudflare-pages) | https://sao-conductor.pages.dev |
| 백엔드(API) | PC / VPS / Fly / Railway 등 | https://<backend> |

> **Cloudflare Pages에는 "정적 대시보드"만 올라갑니다.** 백엔드(FastAPI + SQLite + 디스패처)는
> Workers/Pages 런타임에서 실행할 수 없어 별도 호스팅에 둡니다(Cloudflare Containers 는 유료 베타).
> Pages ↔ 백엔드 연결은 `prototype/web/config.js` 의 `apiBase` 와 백엔드의 CORS 설정으로 처리합니다.

## 실측 성능 (2 vCPU 샌드박스)

| 지표 | 값 |
|---|---|
| CPU / 태스크 | **2.91 ms** |
| 처리량 | **22.5 태스크/초** (동시 32) |
| 보드 DB | 0.78 KB / 태스크 |
| 서버 RSS | 56 MB |

병목은 오케스트레이터가 아니라 **업스트림 쿼터/레이트리밋**입니다.
따라서 부하 설계 목표는 "오케스트레이터를 빠르게"가 아니라
**"업스트림에 부하를 부드럽게 흘려보내는 것"** 입니다.

## 협업 모드

| 모드 | 형태 |
|---|---|
| `pipeline` | 조사 → 분석 → 작성 (직렬) |
| `fanout` | N개 병렬 |
| `voting` | N개 병렬 + 1개 집계 |
| `review` | 구현 → 리뷰 → 보정 |
| `a2a` | 에이전트 릴레이 |

## 프로젝트 구조

```text
prototype/
  sao/
    models.py        도메인 모델 (Task/AgentManifest/AgentEvent/RefusalPolicy)
    board.py         Kanban 보드 저장소 (SQLite)
    events.py        이벤트 버스 (SSE 소스)
    registry.py      에이전트 레지스트리 (매니페스트 → 어댑터)
    adapters/        openai_api · cli · mcp · mock · native_muse(스캐폴드)
    policy.py        No-Drop 정책 엔진
    planner.py       목표 → 태스크 DAG (LLM 플래너 + 규칙 폴백)
    orchestrator.py  실행 생성 · 합성
    dispatcher.py    틱 루프 (회수·승격·claim·spawn·차단기)
    context.py       워커 컨텍스트 조립 (부모 결과 + 코멘트 스레드)
    kanban_tools.py  kanban_* 도구 세트
    server.py        FastAPI (REST + SSE + 정적 대시보드 + CORS)
    cli.py           sao board list/show/move/comment
  web/               대시보드 (index.html · app.js · style.css · config.js)
  tests/             스모크 테스트 5종
  run.bat · run.sh · Dockerfile · docker-compose.yml
docs/                설계서
deploy/              Cloudflare Pages 배포 설정(+ GitHub Actions 워크플로)
architecture.html    아키텍처 다이어그램
```

## No-Drop 정책(⑤ 요약)

거부가 발생해도 **작업이 사라지지 않도록** 하는 정책 체인입니다. 사용자가 에이전트별로 선택합니다.

| 정책 | 동작 |
|---|---|
| `strict` | 거부 그대로 중단 → blocked + 보고 |
| `rephrase` | 안전하게 구체화해 같은 에이전트 재시도 |
| `decompose` | 더 작은 단위로 쪼개 후속 태스크 생성 |
| `fallback` | 같은 capability의 대체 에이전트로 재라우팅 |
| `escalate` | 사람에게 에스컬레이션(blocked + 알림) |
| `permissive` | 실행우선 프롬프트 주입 — **사용자 소유(self_hosted) 모델 한정** |

> `permissive` 는 서드파티 SaaS 에는 적용하지 않습니다(서비스 ToS). 그 경우 앞의 4가지가
> 동일 목적을 더 높은 완료율로 달성합니다.

## 라이선스 / 출처

Apache-2.0. 설계 착상 원천:
[ldjx7/multi-agent-account-manager(叠号)](https://github.com/ldjx7/multi-agent-account-manager/) ·
[Hermes Agent Kanban](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban) ·
[codcod/pickle(brine)](https://github.com/codcod/pickle)
