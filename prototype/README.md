# SAO Conductor — 프로토타입

멀티 에이전트 통합 오케스트레이션 프로토타입 (Python 3.11+ / FastAPI / SQLite WAL / SSE).

설계서: ../docs/SAO_설계서.md · 아키텍처 다이어그램: ../architecture.html

## 실행 형태 요약

| 형태 | 방법 | 대시보드 접속 |
|---|---|---|
| **Windows PC 로컬** | `run.bat` 더블클릭 | http://127.0.0.1:8848 |
| **같은 네트워크의 다른 PC/폰** | `SAO_HOST=0.0.0.0` 로 실행 | http://<PC의 IP>:8848 |
| **Linux/macOS** | `./run.sh` | http://127.0.0.1:8848 |
| **서버(도커)** | `docker compose up -d` | http://<서버 IP>:8848 |

UI는 **브라우저 대시보드**입니다(네이티브 앱 아님). 실행 서버는 PC 안에 프로세스로 떠 있고,
같은 PC의 브라우저가 http://127.0.0.1:8848 로 붙습니다.

---

## 1) Windows PC 에서 바로 실행

사전 조건: Python 3.11 이상 (https://www.python.org/downloads/ — 설치 시 **"Add Python to PATH"** 체크)

~~~text
1) prototype 폴더를 PC 의 아무 곳이나 복사 (예: C:\SAO)
2) run.bat 더블클릭
   - python 이 없으면 오류 안내 후 종료
   - 의존성( fastapi / uvicorn / httpx / pyyaml / pydantic )이 없으면 자동 설치(1~2분)
3) 자동으로 브라우저가 뜨지 않으므로 Chrome/Edge 로 http://127.0.0.1:8848 접속
4) 종료는 창에서 Ctrl+C
~~~

PowerShell 로 직접 실행하려면:

~~~powershell
cd C:\SAO
py -3 -m pip install -r requirements.txt
py -3 -m uvicorn sao.server:app --host 127.0.0.1 --port 8848
~~~

### 같은 네트워크의 다른 기기에서도 접속

~~~powershell
# 0.0.0.0 으로 바인딩하면 같은 Wi-Fi 의 다른 PC/폰에서 접속 가능
py -3 -m uvicorn sao.server:app --host 0.0.0.0 --port 8848
~~~
→ http://192.168.x.x:8848 로 접속 (Windows 방화벽에서 8848 포트 인바운드 허용 필요)

## 2) Linux / macOS

~~~bash
pip install -r requirements.txt
./run.sh
~~~

## 3) 서버 배포 (Docker)

~~~bash
docker compose up -d --build
docker compose logs -f sao
~~~

- SQLite(WAL) 는 `./data` 볼륨에 영속화됩니다. 컨테이너를 지워도 보드는 유지됩니다.
- `docker-compose.yml` 의 `SAO_LLM_*` 3개를 `.env` 로 채우면 LLM 플래너가 켜집니다(미설정 시 규칙 플래너).
- healthcheck 로 `/api/health` 를 주기적으로 확인합니다.

## 4) 서버 배포 시 주의사항

| 항목 | 내용 |
|---|---|
| **디스패처 단일 활성** | 같은 보드를 두 프로세스가 동시에 돌리면 태스크가 중복 실행됩니다. 서버 1대면 문제없고, 여러 대를 쓸 때만 리드 선출(Postgres SKIP LOCKED 등)이 필요합니다. |
| **역방향 프록시** | nginx/Caddy 앞단에 두면 SSE 응답이 버퍼링됩니다. `proxy_buffering off;` 또는 SSE 경로만 무버퍼링 처리하세요. |
| **시크릿** | `api_key_env` 로 환경변수만 참조 (매니페스트에 키를 평문으로 쓰지 않음) |
| **백업** | `sao_board.db` + `-wal` 파일 2개가 세트입니다. 둘 다 백업하거나 서버를 잠깐 내린 뒤 복사하세요. |

---

## 빠른 시작 (Linux/macOS 데모)

~~~bash
cd /workspace/output/prototype
pip install -r requirements.txt
./run.sh                    # http://127.0.0.1:8848
~~~

브라우저에서 http://127.0.0.1:8848 접속 →
왼쪽에서 목표 입력 + 모드 선택 → "실행 시작" → Kanban 보드에서 실시간 진행 확인.

오프라인(키 불필요) 기본 에이전트는 `agents.yaml` 의 mock-* 3종입니다.

## 구조

~~~text
sao/
  models.py        도메인 모델 (Task/AgentManifest/AgentEvent/RefusalPolicy)
  board.py         Kanban 보드 저장소 (tasks/links/comments/events/runs/quotas)
  events.py        인프로세스 이벤트 버스 (SSE 소스)
  registry.py      에이전트 레지스트리 (매니페스트 → 어댑터 팩토리)
  adapters/        base · openai_api · cli · mcp · mock · native_muse(스캐폴드)
  policy.py        No-Drop 정책 엔진 (거부 감지 + 6종 정책)
  planner.py       목표 → 태스크 DAG (LLM 플래너 + 규칙 폴백)
  orchestrator.py  실행 생성 · 결과 합성
  dispatcher.py    틱 루프 (회수·승격·claim·spawn·차단기)
  context.py       워커 컨텍스트 조립 (부모 결과 + 코멘트 스레드)
  kanban_tools.py  kanban_* 도구 세트 + 실행기
  server.py        FastAPI (REST + SSE + 정적 대시보드)
  cli.py           sao board list/show/move/comment
web/               대시보드 (index.html · app.js · style.css)
tests/             스모크 테스트 5종
run.bat            Windows 실행 스크립트
run.sh             Linux/macOS 실행 스크립트
Dockerfile         서버 배포용 이미지
docker-compose.yml 서버 배포용 오케스트레이션
~~~

## 검증

~~~bash
python3 -m pytest tests/ -q      # 5 passed
~~~

| 테스트 | 내용 |
|---|---|
| test_task_lifecycle_and_links | 상태머신·의존성 승격·원자적 claim |
| test_progress_formula | 진행률 산식 |
| test_refusal_detection | 거부 패턴/finish_reason 감지 |
| test_pipeline_run_completes | 조사→분석→작성 3태스크 순차 완료 |
| test_no_drop_policy_on_refusal | 거부 발생 시 정책 이벤트 기록 후 재라우팅/에스컬레이션 |

## 실서비스 연결

`agents.yaml` 에 아래와 같이 추가하고 `POST /api/agents/reload` 를 호출하면 즉시 반영됩니다.

~~~yaml
agents:
  - id: gpt-mini
    kind: openai_api
    base_url: https://api.openai.com/v1
    model: gpt-4o-mini
    api_key_env: OPENAI_API_KEY
    capabilities: [chat, reasoning, tools, writing]
    policy: [rephrase, decompose, fallback, escalate]

  - id: claude-cli
    kind: cli
    command: claude
    args: ["-p"]
    capabilities: [chat, code]
~~~

LLM 플래너를 쓰려면:

~~~bash
export SAO_LLM_BASE_URL=https://api.openai.com/v1
export SAO_LLM_MODEL=gpt-4o-mini
export SAO_LLM_API_KEY=sk-...
~~~

미설정 시 규칙 기반 플래너가 자동 대체됩니다.

## 주요 API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | /api/health | 상태 |
| GET | /api/board | 보드 스냅샷 |
| GET | /api/tasks/{id} | 태스크 + 코멘트 + 이벤트 + 링크 |
| POST | /api/tasks/{id}/comment | 코멘트(다음 스폰 컨텍스트에 포함) |
| POST | /api/runs | 실행 생성 {goal, mode, agents[], policy[]} |
| GET | /api/agents · POST · DELETE | 에이전트 관리 |
| GET | /api/events/stream | SSE 진행상황 스트림 |
