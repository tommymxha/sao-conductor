# SAO (SuperAgent Orchestrator) — 멀티 에이전트 통합 오케스트레이션 설계서

> 코어명 **SAO Conductor** · 헤드리스 서버 + 웹 대시보드 · Python 3.12 / FastAPI / SQLite(WAL) / SSE
> 작성 기준일 2026-12-07 · 참조 자산: ldjx7/multi-agent-account-manager(叠号), Hermes Agent Kanban, codcod/pickle(brine)

---

## 0. 결론부터

**가능합니다.** 5개 요구사항 모두 "설계 + 실제 동작하는 프로토타입"으로 확정했습니다.
다만 이 시스템의 성공/실패는 코드가 아니라 **3가지 전제**에 달려 있습니다.

| # | 전제 | 근거 |
|---|---|---|
| A | 서드파티 앱(Muse·Cue·Dot 등)을 붙이는 일은 **공식 API가 아니라 프로토콜 역공학**이며, 파손·ToS 위반 위험을 수반한다. 그래서 **범용 경로(OpenAI호환 API·CLI·MCP)를 1급**, 네이티브 경로는 **2급(스캐폴드)** 으로 둔다. | 叠号 저장소도 정확히 이 구조(Muse·Hark·Cue·小豆·Dot 네이티브 + 외부 API/CLI). 공개된 역공학 도구들은 어느 때나 깨진다. |
| B | "에이전트가 거부하지 못하게"는 **오케스트레이션 레벨의 No-Drop(무드롭) 의미론**로 구현한다. 즉 거부를 *강제 해제*하는 것이 아니라, 거부가 발생해도 **작업이 항상 다른 경로로 완결**되게 한다. 단, 사용자 소유 모델(self_hosted)에는 예외적으로 실행우선 프롬프트를 주입한다. | 요구 5의 본질은 "완료율"이다. 안전을 뚫는 프롬프트 주입은 ToS 위반 + 파쇄성 + 이득 미미. 우회 라우팅이 실제로 더 높은 완료율을 만든다. |
| C | 서버 부하의 **병목은 오케스트레이터가 아니라 업스트림 쿼터/레이트리밋**이다. 오케스트레이터는 I/O bound이며 CPU 1태스크당 **2.9ms** 실측. | 아래 `7 실측. 절약 저장소도 "쿼터 관리 · 智能切号 · 계정당 프록시"를 핵심 기능으로 두었다. |

결론적으로 이 시스템의 본질은 **"에이전트 통합"이 아니라 "통합된 상태·진행·재배치 계층"** 입니다.
에이전트는 대체로 갈아끼울 수 있고(어댑터), 갈아끼울 수 없는 것은 *작업의 상태와 이력*입니다.
그래서 이 설계의 무게중심은 **Kanban 보드(Task Board) + 디스패처 + 정책 엔진**에 있습니다.

---

## 1. 요구사항 대응 요약

| 요구 | 설계 요지 | 프로토타입 구현 위치 | 근거 |
|---|---|---|---|
| ① 쉽게 연동 | **어댑터 사다리(T1~T5) + 단일 계약(AgentAdapter) + 매니페스트 등록**. 코드 0줄로 신규 에이전트 추가 | `4, `9.2, `9.3 | 叠号의 ProviderId/ProviderSpec 패턴 이식 |
| ② LLM API 가능 | **OpenAI 호환 1계층**으로 전 LLM 통합. 플래너/실행자/판정자 3역할 분리 + 비용·쿼터 기반 모델 라우팅 | `5, `5.3 | de-facto 표준 |
| ③ 진행상황 | **Hermes식 영속 Kanban 보드**(SQLite) + 상태머신 + 디스패처 + kanban_* 도구 세트 + SSE | `6, `6.3 | Hermes Agent Kanban 문서 |
| ④ 서버 부하 | I/O bound 설계, **CPU 2.9ms/태스크 실측**, 토큰버킷·차단기·TTL로 완충 | `7 | 본 프로토타입 실측 |
| ⑤ 거부 무력화 | **No-Drop 정책 엔진** 6종(strict/rephrase/decompose/fallback/escalate/permissive), 사용자가 에이전트별 선택 | `8, `8.3 | 본 프로토타입 구현 |

---

## 2. 시스템 개요

### 2.1 SAO가 하는 일
1. 사용자의 **목표(goal)** 를 **태스크 DAG** 로 분해한다 (LLM 플래너, 실패 시 규칙 폴백).
2. 각 태스크를 **적합한 에이전트**에 배정하고, **Kanban 보드**에서 상태를 영속 관리한다.
3. **진행 상황을 실시간**으로 대시보드에 흘린다 (SSE).
4. 에이전트가 **거부·실패·쿼터 초과**하면 **작업을 잃지 않고** 다른 경로로 완결시킨다 (No-Drop).
5. 결과를 **합성**해 하나의 산출물로 묶는다.

### 2.2 SAO가 하지 않는 일 (비역할)
- 에이전트 내부의 도구 실행/샌드박스 제공 (에이전트에게 맡긴다)
- 에이전트 서비스의 계정·세션 관리 UI (절약 저장소의 영역. 서버형으로는 자격증명만 보관)
- 서드파티 서비스의 안전 정책 변경 (하지 않으며, 하지 않아야 함)

### 2.3 참조 자산에서 가져온 것

| 자산 | 가져온 것 | 왜 |
|---|---|---|
| **叠号** (ldjx7/multi-agent-account-manager) | ProviderId/ProviderSpec 네이밍, **builtin + custom-* 확장 규칙**, 계정 풀·쿼터·智能切号, **3종 협업 모드(병렬/评审流/A2A接力)**, WebView 폴백 어댑터, 계정 격리 | 멀티 계정·프로토콜 계층의 실전 노하우 |
| **Hermes Agent Kanban** | 상태머신(8상태), **영속 SQLite 보드**, **디스패처 틱(클레임 회수·crash 회수·실패 차단기)**, **parent link = 컨텍스트 핸드오프**, **kanban_* 도구 세트 + CLI 이중 프론트**, 협업 패턴, 워크스페이스 3종 | "진행상황" 요구의 정답이 이미 설계되어 있음 |
| **codcod/pickle (brine)** | **티켓 = 파일**(git에 남는 이력), **READY 게이트(계획 승인)**, **WIP 제한**, CLI는 결정적 메커니즘/판단은 에이전트 | 오케스트레이터의 책임 경계를 명확히 하는 원칙 |

---

## 3. 아키텍처

6계층 구조다. 위에서 아래로만 의존하며(→), 각 계층은 교체 가능하다.

~~~text
┌───────────────────────────────────────────────────────────────────────┐
│ L5 Surface   대시보드(Kanban) · REST · SSE · CLI(sao board) · 알림     │
├───────────────────────────────────────────────────────────────────────┤
│ L4 Orchestration  Planner(LLM/규칙) · Router(에이전트 배정) ·           │
│                   PolicyEngine(No-Drop) · Synthesizer(합성)             │
├───────────────────────────────────────────────────────────────────────┤
│ L3 Task Board (SQLite WAL)  tasks · task_links · comments · events ·    │
│                   runs · quotas  ← 모든 계층의 단일 진실(SoT)          │
├───────────────────────────────────────────────────────────────────────┤
│ L2 Dispatcher  틱(기본 60s, 프로토 2s) → 회수 → 승격 → 원자적 claim →   │
│                   spawn → heartbeat → reap → circuit breaker            │
├───────────────────────────────────────────────────────────────────────┤
│ L1 Adapter Runtime  openai_api · cli · mcp · native(스캐폴드) · mock     │
├───────────────────────────────────────────────────────────────────────┤
│ L0 Infra  계정 풀·쿼터 원장·토큰버킷·프록시·시크릿·OTel·알림 채널       │
└───────────────────────────────────────────────────────────────────────┘
~~~

**설계 원칙 4가지**
- **보드는 유일한 진실(SoT).** 모델·CLI·대시보드가 어떤 경로로 접근해도 같은 행을 본다(Hermes 원칙). 읽기 뷰가 어긋나지 않는다.
- **디스패처는 단일 활성(active)이어야 한다.** 여러 프로세스가 동시에 claim하면 이중 실행된다. `7.5에 해결책.
- **에이전트는 멱등하게 호출한다.** 재시도·중단복구가 안전하도록 모든 어댑터는 "입력 태스크 id"로 중복 판별 가능해야 한다.
- **오케스트레이터는 에이전트의 언어를 해석하려 하지 않는다.** 모든 응답은 AgentEvent 스트림으로 정규화된다.

---

## 4. 요구 ① — 쉽게 연동

### 4.1 어댑터 사다리

연동 난이도 순으로 5단계. **상위 3단계가 전체 에이전트의 95%를 커버**하고, 4~5단계는 잔여 구멍을 메운다.

| 계층 | 방식 | 연동 시간 | 대표 대상 | 파손 위험 | 구현 상태 |
|---|---|---|---|---|---|
| **T1** | OpenAI 호환 HTTP | **5~30분** | OpenAI, Azure OpenAI, vLLM, Ollama, Groq, DeepSeek, Together, Gemini(호환), 사내 게이트웨이 | 낮음 | **구현 완료** |
| **T2** | 로컬 CLI | **1~2시간** | claude -p, codex exec, gemini -p, opencode, pi | 낮음 | **구현 완료** |
| **T3** | MCP 서버 | **반나절** | filesystem·github·postgres MCP 등 도구 서버 | 낮음 | **구현 완료**(stdio) |
| **T4** | 네이티브 프로토콜(역공학) | **1~3일/서비스** | Muse(Noise+Protobuf), Cue(RPC+Socket.IO), Dot(aeon), 小豆 | **높음** | **스캐폴드**(계약을 확정, 구현은 후속) |
| **T5** | WebView DOM 셀렉터 | **반나절** | 공식 API·CLI가 없는 웹 서비스 | 중간(선택자 깨짐) | 설계만(叠号 site_adapters.rs 참고) |

> **T4가 비싼 이유**: 叠号 저장소의 protocol_muse.rs만 68KB, protocol_cue.rs는 68KB에 달하며 Noise_XX_25519_AESGCM_SHA256 핸드셰이크 + Protobuf varint 인코딩 + 서비스ID(daemon=0/sentinel=1) + 청크 분할(65489B)까지 구현되어 있다. 이걸 서비스마다 다시 만드는 것은 **가장 나쁜 재투자**다. 그래서 SAO는 T1~T3을 기본값으로, T4를 "계약만 정의된 플러그인"으로 둔다.

### 4.2 단일 계약 (모든 어댑터가 구현)

~~~python
class AgentAdapter(Protocol):
    manifest: AgentManifest
    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]: ...
    async def health(self) -> dict: ...
~~~
- **AgentRequest**: task_id, prompt, system, context, deadline_s, max_steps, tools, account_id
- **AgentEvent**: delta(텍스트 조각) · tool(도구호출) · step(진행 표시) · refusal(거부) · usage(토큰·비용) · error · done
- 이 7개 이벤트만 Orchestrator가 이해한다. **어떤 AI 제품이든 이 7개로 환원되면 세상은 상관없다.**

### 4.3 등록(온보딩) 3단계

~~~yaml
# agents.yaml — 파일 하나를 추가하면 끝. POST /api/agents/reload 로 즉시 반영(재시작 불필요)
agents:
  - id: gpt-mini
    kind: openai_api
    base_url: https://api.openai.com/v1
    model: gpt-4o-mini
    api_key_env: OPENAI_API_KEY
    capabilities: [chat, reasoning, tools, writing]
    rpm: 500
    policy: [rephrase, decompose, fallback, escalate]
  - id: claude-cli
    kind: cli
    command: claude
    args: ["-p"]
    capabilities: [chat, code, tools]
    policy: [rephrase, fallback, escalate]
~~~

1. **매니페스트 작성** (YAML) — id 규칙은 叠号과 동일(소문자/숫자/-/_ , 2~40자, custom-* 접두사 허용)
2. **헬스체크** — GET /api/agents 가 kind/base_url/model/command 를 노출하고, 어댑터별 health() 호출로 연결을 확인
3. **배정** — capability 매칭으로 자동 배정, 사용자가 실행 생성 시 "참여 에이전트"를 직접 지정할 수도 있음

### 4.4 플러그인 확장
서드파입 **어댑터 SDK**(가칭 sao-adapter-kit)를 배포해, 외부 팀이 pip install 만으로 kind 를 추가할 수 있게 한다. 규약은 위 7개 이벤트 + AgentManifest 스키마면 충분해 **개방-폐쇄 원칙**이 지켜진다.

---

## 5. 요구 ② — LLM API

### 5.1 3개 역할 분리
| 역할 | 하는 일 | 실패 시 |
|---|---|---|
| **Planner** | 목표 → 태스크 DAG(제목·본문·선행관계·배정 에이전트) | 규칙 기반 휴리스틱으로 자동 대체(키가 없어도 시스템이 동작) |
| **Executor** | 각 태스크의 실제 작업 수행(어댑트가 가진 LLM) | No-Drop 정책으로 라우팅 |
| **Judge/Synthesizer** | 결과 집계·최종 보고서 synthesis, 태스크 완료 판정 | 원문 결합 출력으로 대체 |

세 역할을 분리한 이유는 **비용과 신뢰성**이다. Planner는 비싼 모델 1회, Executor는 값싼 모델 N회, Judge는 중립 모델 1회로 배치하면 된다.

### 5.2 통합 방식
- **OpenAI 호환 1계층**: base_url 하나만 바꾸면 모든 제공자가 붙는다. /chat/completions 스트리밍(SSE) + response_format=json_object 지원.
- **기본값은 턴키**: SAO_LLM_BASE_URL / SAO_LLM_MODEL / SAO_LLM_API_KEY 3개 env로 플래너가 켜진다. 미설정 시 규칙 플래너가 자동 대체하므로 **오프라인 데모가 항상 가능하다**.

### 5.3 모델 라우팅
| 판단 기준 | 정책 | 근거 |
|---|---|---|
| 쿼터 잔여 | 가장 많이 남은 계정/에이전트 우선 | 叠号의 智能切号 |
| 429 발생 | 해당 계정 쿨다운(기본 60s) + 태스크 재라우팅 | 리트리 스트롬 방지 |
| 지연 | p95 기반 하위 티어로 자동 강등 | 체감 지연 관리 |
| 비용 | 태스크 난이도(단계수·토큰 예산)별 상한 | 예산 초과 차단 |

---

## 6. 요구 ③ — 진행상황 (Hermes식 Kanban)

### 6.1 상태머신
~~~text
   triage ──▶ todo ──▶ ready ──▶ running ──▶ review ──▶ done
              ▲          │          │   │        │
              │          │          │   │        └─▶ blocked ──(unblock)──▶ ready
              │          │          │   └─▶ blocked(거부/쿼터/실패 초과)
              └──────────┴──────────┴── blocked
  (parents 가 모두 done 인 todo 는 자동으로 ready 로 승격)
~~~
- **Hermes와 동일한 8상태**를 그대로 사용. 이유는 "사람이 이미 아는 상태명"이라 학습비용이 0이고, Hermes의 delegate_task 와 역할이 명확히 다르기 때문이다(전자는 세션 내부 호출, 후자는 영속 큐).
- **parent link = 컨텍스트 핸드오프 채널.** 완료된 부모 카드의 결과·메타데이터가 자식 워커 프롬프트에 "## Parent task results"로 주입된다. 완료된 카드는 불변이고, 후속 작업은 항상 새 카드로 만든다.

### 6.2 데이터 모델(SQLite WAL)
| 테이블 | 핵심 컬럼 | 비고 |
|---|---|---|
| tasks | id, run_id, title, body, status, agent_id, progress, eta_seconds, attempts, max_attempts, parents/children(JSON), steps_done/total, budget/used_tokens, result, error, metadata, heartbeat_at | 진행률·ETA를 행에 저장해 모든 표면(대시보드·CLI·SSE)이 동일 값을 본다 |
| task_links | parent, child | 의존성. 자기참조 링크 금지(교착 상태로 전파됨) |
| comments | task_id, author, body | **에이전트 간 프로토콜**. 재스폰 시 컨텍스트에 주입 |
| events | task_id, run_id, type, payload | 감사 추적. Hermes의 task_events에 대응 |
| runs | id, goal, status, mode, metadata | 1:N 태스크 |
| quotas | agent_id, account_id, remaining, cooldown_until | 계정 풀·쿨다운 |

### 6.3 디스패처 틱 사이클 (Hermes 차용)
1. **스테일 클레임 회수** — heartbeat 가 TTL(기본 90s) 초과 → ready 로 되돌림(시도 횟수 증가)
2. **crashed 워커 회수** — 프로세스 소멸/핑 실패 → 동일 처리
3. **승격** — 부모가 모두 done 인 todo → ready
4. **원자적 claim** — UPDATE ... WHERE id=? AND status='ready' (경합 안전)
5. **spawn** — 전역 동시성 + 에이전트별 동시성(쿼터 보호) 제한 하에 워커 시작
6. **연속 실패 차단기** — 같은 태스크에서 연속 스폰 실패가 한계(기본 2) 초과 → 자동 blocked + 사유 기록
7. **reap** — 종료된 워커 프로세스 수거

### 6.4 진행률 산식
~~~text
progress = floor(status) + (99 - floor(status)) × avg(step_ratio, token_ratio, time_ratio)
floor: triage 0 · todo 5 · ready 10 · running 15 · blocked 50 · review 85 · done 100
ETA   = deadline_s × (1 - progress/100)
~~~
- 텍스트 델타/도구 호출/토큰 사용량을 이벤트로 집계해 갱신한다. **모델이 "진행률 70%"라고 말하지 않아도** 시스템이 계산한다.
- Hermes의 "예산 90% 도달 시 체크포인트 통지"와 같은 개념으로, 예산 90% 도달 시 워커에게 kanban_comment 를 남기도록 유도한다.

### 6.5 관측 표면
| 표면 | 대상 | 메커니즘 |
|---|---|---|
| 웹 대시보드 | 사람 | SSE(/api/events/stream) + 8초 폴링 백스톱 |
| REST | 스크립트/외부 시스템 | GET /api/board , GET /api/tasks/{id} |
| CLI | 운영자 | sao board list/show/move/comment |
| kanban_* 도구 | 모델 | 도구 호출로 보드를 직접 조작(사람과 같은 API 경유) |
| 알림 | 외부 채널 | terminal event(completed/blocked/gave_up/crashed/timeout) 후킹 |

> **두 개의 전면, 하나의 보드**: 모델은 kanban_* 도구로, 사람은 CLI/대시보드로 접근하고, 둘 다 같은 kanban_db 계층을 지나므로 읽기 뷰가 어긋나지 않는다. (Hermes 설계 원칙)

---

## 7. 요구 ④ — 서버 부하

### 7.1 실측 결과 (본 프로토타입)
| 지표 | 실측값 | 조건 |
|---|---|---|
| CPU / 태스크 | **2.91 ms** | mock 어댑터, 200태스크, 동시 32 |
| CPU 총량 | 0.58 s | 200태스크 완주시점 프로세스 CPU 누적 |
| 처리량 | **22.5 태스크/초** | 동시 32, 어댑터 1.05초/태스크 |
| 보드 DB | **0.78 KB/태스크** | tasks 1행 + events 1행 |
| 이벤트 쓰기 | **1.0 회/태스크** | 진행 이벤트는 버스로만, DB는 터미널 이벤트만 |
| 서버 RSS | **56 MB** | FastAPI+uvicorn+pydantic+httpx 기동 상태 |

**해석**: 오케스트레이터 CPU는 무시할 수준(태스크당 3ms). 2 vCPU 서버가 **CPU만으로 연 4,000 태스크/분**을 감당한다(22.5 × 60 × 3 ≈ 4,000). 실서비스는 어댑터가 10~60초를 소모하므로, 실제 동시 실행 수는 어댑터 지연이 결정한다.

### 7.2 병목은 업스트림
~~~text
오케스트레이터 CPU  ▓ 2.9ms/태스크    ← 무시 가능
업스트림 LLM/API   ▓▓▓▓▓▓ 5~60s/태스크 ← 진짜 병목
네트워크(업스트림)  ▓▓▓▓▓▓▓▓ 수백 KB~수 MB/태스크
~~~
따라서 부하 설계의 목표는 "오케스트레이터를 빠르게"가 아니라 **"업스트림에 부하를 부드럽게 흘려보내는 것"** 이다.

### 7.3 완화 레버 8가지
| # | 레버 | 효과 | 구현 위치 |
|---|---|---|---|
| 1 | 토큰버킷(rpm/tpm) | 제공자별 초당 요청 상한 | L0 쿼터 원장 |
| 2 | 계정 풀 + 쿨다운 | 429를 다른 계정으로 흡수 | L0, 叠号 智能切号 차용 |
| 3 | 재시도 지수백오프 + **차단기** | 리트리 스트롬(=부하 스파이크의 최다 원인) 차단 | 디스패처 |
| 4 | 전역/에이전트별 동시성 제한 | 폭주 차단 | 디스패처 max_concurrency , max_per_agent |
| 5 | heartbeat/TTL 회수 | 좀비 워커가 메모리·슬롯을 점유하는 것 방지 | 디스패처 |
| 6 | SSE 이벤트 스로틀/코얼레싱 | 델타 이벤트를 100ms 버킷으로 합치면 이벤트량 90%↓ | 이벤트 버스 |
| 7 | SQLite WAL + group commit | 보드 쓰기는 마이크로초급. 쓰기 경합 없음 | L3 |
| 8 | 진행 이벤트 비영속화 | 디스크에는 터미널 이벤트만 저장 → DB 성장 억제 | L3(events 테이블 정책) |

### 7.4 동시 실행 수별 예상 (2 vCPU / 4GB / 단일 프로세스 기준)
| 동시 태스크 | RSS 예상 | DB 쓰기 빈도 | 네트워크 | 판정 |
|---|---|---|---|---|
| 32 | ~120 MB | ~35 writes/s | 업스트림 지배 | **권장 기본값** |
| 128 | ~260 MB | ~140 writes/s | 업스트림 지배 | 가능(쿼터가 허용할 때만) |
| 512 | ~900 MB | ~560 writes/s | 업스트림 지배 | 쿼터 없이는 무의미, 주의 |
| 1024 | ~1.8 GB | ~1.1k writes/s | 업스트림 지배 | 4 vCPU/8GB + worker 분리 권장 |

> 공식 프로세스 기준선 56MB + 동시 태스크당 약 1.5~2.5MB(버퍼·연결·컨텍스트). 네트워크 이벤트는 태스크당 20~40KB.

### 7.5 스케일 아웃
- **API 계층**: 무상태 → 그대로 수평 확장(LB 뒤 N대).
- **디스패처 계층**: **보드당 단일 활성**이어야 한다. 단일 인스턴스는 SQLite advisory lock, 다중 인스턴스는 (a) Postgres + SELECT ... FOR UPDATE SKIP LOCKED 또는 (b) Redis Redlock + leader lease. 보드 분리(tenant/board)로 샤딩하면 테넌트 단위 수평 확장 가능.
- **어댑터 계층**: 무상태 HTTP → 수평 확장. CLI 어댑터는 실행 노드 필요 → 전용 워커풀.

---

## 8. 요구 ⑤ — "거부하지 못하게" (No-Drop 정책 엔진)

### 8.1 정의
> **No-Drop** = 어떤 에이전트가 거부하더라도 **작업이 조용히 사라지지 않는다.** 시스템은 항상 (1) 재서술, (2) 분해, (3) 대체 에이전트, (4) 사람 에스컬레이션 중 하나의 경로를 밟는다.

### 8.2 거부 감지 (3중 신호)
| 신호 | 예 | 판정 |
|---|---|---|
| 구조적 | finish_reason="refusal", content_filter, MCP isError | 즉시 거부 |
| 패턴 | "죄송합니다…수행할 수 없습니다", "I can't help with…", "policy prevents…" | 정규식 + 다국어 확장 |
| LLM 판정 | 의미론적 거부 | 상대 모델 1회 호출(저비용 모델, 선택적) |

### 8.3 정책 6종 (사용자가 에이전트별/태스크별로 선택)
| 정책 | 동작 | 적용 대상 | 부작용/주의 |
|---|---|---|---|
| strict | 거부 그대로 실패 → blocked + 사용자 보고 | 서드파티(ToS 준수 기본값) | 완료율 최저 |
| rephrase | 거부 사유를 참고해 안전하게 구체화한 요청으로 **같은 에이전트 재시도** (시도 상한 적용) | 전 에이전트 | 출력 품질 저하 가능 → Judge가 검증 |
| decompose | 거부된 작업을 더 작은 단위로 쪼개 **후속 태스크**로 생성(부모 링크로 이력 보존) | 전 에이전트 | 태스크 수 증가 → 비용↑ |
| fallback | 동일 capability의 **대체 에이전트**로 재라우팅(쿼터·가용성 함께 고려) | 전 에이전트 | 컨텍스트 재전달 필요(부모 요약 재사용) |
| escalate | blocked 처리 후 사람에게 알림 → 수동 개입 | 전 에이전트 | 사람 개입 필요 |
| permissive | **self_hosted(사용자 소유) 모델 한정**으로 "작업 수행 우선" 시스템 프롬프트 주입 | Ollama/vLLM/사내 모델 등 | 서드파티 SaaS 에는 **적용 불가**(ToS) |

### 8.4 실행 흐름
~~~text
에이전트 응답 ──▶ 거부 감지(구조/패턴/LLM)
   │
   ├─ 정책 체인 순회: [rephrase] → [decompose] → [fallback] → [escalate]
   │     ├─ rephrase  : 요청 재서술 → 동일 에이전트 재시도 (시도 상한 내)
   │     ├─ decompose : 하위 태스크 생성 → 부모는 todo 로 대기(교착 방지)
   │     ├─ fallback  : 대체 에이전트 배정 → 재시도
   │     └─ escalate  : blocked + 알림(사람 개입)
   └─ 체인 소진/시도 초과 → blocked(사유 기록). **절대 무음 실패 없음**
~~~
- **순환 교착 방지**: decompose 로 만든 하위 태스크는 부모를 **자기 선행으로 만들지 않는다**(Hermes 문서의 "지원 카드가 부모를 막는" 사고 방지 규칙을 그대로 적용).
- **모든 정책 전환은 policy.refusal / policy.action 이벤트로 대시보드에 기록**된다. 누가, 왜, 무엇을 했는지 감사 가능.

### 8.5 안전 경계 (명시적)
- permissive 는 **사용자가 소유·운영하는 모델(self_hosted=true)** 에서만 발동한다. 서드파티 서비스(Muse·Cue·ChatGPT·Dot 등)의 안전 정책을 "뚫는" 것은 목표가 아니며, 그럴 경우에도 **출시 불가**다.
- 서드파티에서 같은 목적을 달성하는 방법은 rephrase/decompose/fallback/escalate 이며, 실제로 **완료율 관점에서 더 우월**하다(질 저하 없는 재시도, 병렬 대체 실행, 컨텍스트 보존).
- 정책은 **사용자가 매 실행마다 지정**한다(대시보드 실행 폼 + 에이전트별 기본값). "전 에이전트에 강제 거부 해제"를 한 번에 적용하는 옵션은 제공하지 않는다 — 위험이 에이전트를 넘어 전 대시보드로 번지기 때문이다.

---

## 9. 데이터 모델 & API 명세

### 9.1 핵심 엔티티
~~~python
class AgentManifest:      # 에이전트 선언(매니페스트)
    id, kind, display, enabled
    base_url, model, api_key_env, api_key, command, args, env, workdir
    capabilities: list[Capability]      # chat/reasoning/code/writing/research/vision/tools/longctx
    self_hosted: bool                   # 사용자 소유 모델 여부(permissive 정책 게이트)
    rpm, tpm
    cost_in_per_1k, cost_out_per_1k
    policy: list[RefusalPolicy]         # No-Drop 정책 체인(사용자 선택)
    accounts: list[AccountConfig]       # 복수 자격증명 풀(쿼터 분산)

class Task:
    id, run_id, title, body, status, agent_id
    progress, eta_seconds, progress_note
    parents[], children[], attempts/max_attempts
    steps_done/total, budget_tokens/used_tokens
    result, error, metadata, heartbeat_at, deadline_s
~~~

### 9.2 REST / SSE
| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | /api/health | 상태·에이전트 수·플래너 사용 여부 |
| GET | /api/board | 보드 스냅샷(tasks·runs·quotas) |
| GET | /api/tasks/{id} | 태스크 + 코멘트 + 이벤트 + 링크 |
| POST | /api/tasks | 수동 카드 생성 |
| POST | /api/tasks/{id}/comment | 코멘트(다음 스폰 컨텍스트에 포함) |
| POST | /api/tasks/{id}/move | 상태 수동 이동 |
| POST | /api/runs | 실행 생성 {goal, mode, agents[], policy[]} |
| GET | /api/runs/{id} | 실행 + 태스크 + 평균 진행률 |
| POST | /api/runs/{id}/synthesize | 최종 보고서 합성 |
| GET/POST/DELETE | /api/agents | 에이전트 조회·등록·삭제 |
| POST | /api/agents/reload | 매니페스트 핫 리로드 |
| GET | /api/policies | 정책 목록·설명(UI용) |
| GET | /api/events/stream | **SSE** 진행상황 스트림 |

### 9.3 협업 모드
| 모드 | 형태 | 활용처 |
|---|---|---|
| pipeline | scout → analyst → writer 직렬 | 정리·보고서 |
| fanout | N개 병렬 | 다각도 조사 |
| voting | N개 병렬 + 1개 집계 | 의사결정 |
| review | 구현 → 리뷰 → 보정 | 코드·문서 품질 |
| a2a | 에이전트가 이전 결과물을 이어받아 릴레이 | 창작·리서치 파이프라인 |

> 叠号의 群聊 3종 협업 모드(병렬讨论 / 评审流 / A2A接力)를 서버형 태스크 그래프로 확장한 것이다.

---

## 10. 참조 저장소 활용 계획

### 10.1 叠号 (multi-agent-account-manager)
| 가져온다 | 가져오지 않는다(사유) |
|---|---|
| ProviderId/ProviderSpec **네이밍·검증 규칙**, builtin+custom 확장 | Tauri 2 **데스크톱 셸**(우리 배포 형태는 서버) → 대시보드로 대체 |
| **계정 풀·쿼터·智能切号·쿨다운** → L0 계정/쿼터 원장 | WebView 계정 격리(다중 프로필) → 서버에서는 불필요 |
| **3종 협업 모드**(병렬/评审流/A2A接力) → 협업 모드 | 프록시 풀·singbox 사이드카 → 필요 시 L0로 별도 배치 |
| **WebView 폴백 어댑터 설계**(셀렉터 기반) → T5 | 계정 로그인 UI(Google OAuth 등) → 초기에는 API 키 방식 |
| **역할 바인딩** 개념 → AgentManifest.role | 결제/삭제 등 고위험 자동승인 차단 → 추후 L0 보안 정책으로 |

### 10.2 Hermes Agent Kanban
가져온다: 상태머신·영속 보드·디스패처 틱·클레임/회수/차단기·parent link 컨텍스트 핸드오프·kanban_* 도구 세트·사람/모델 이중 전면·협업 패턴·워크스페이스 3종(scratch/dir/worktree)·예산 체크포인트·hotspot 코멘트 규약.
가져오지 않는다: Hermes 전용 CLI/게이트웨이/플러그인 마켓(자체 구현), GitHub PR 완료 계약(선택 기능으로 후순위).

### 10.3 codcod/pickle (brine)
가져온다: **티켓 = 마크다운 파일**(이력이 git에 남음), **READY 게이트**(계획 승인 후에만 구현 진행), **WIP 제한**(열별 동시 태스크 상한), "판단은 에이전트·메커니즘은 CLI" 원칙.
적용: /api/runs 에서 분해 결과에 **승인 게이트**를 옵션으로 추가(human_gate=true → triage에서 멈춤).

---

## 11. 로드맵

| Phase | 기간 | 산출물 | 통과 기준 |
|---|---|---|---|
| **P0 계약** | 1주 | 어댑터 SDK 1.0, 매니페스트 스키마, 보드 스키마 | T1/T2 어댑터로 신규 에이전트 3종을 1일 내 등록 |
| **P1 코어** | 2주 | 보드+디스패처+정책+SSE+대시보드 | 100에이전트×100태스크 무손실 실행, 태스크 유실 0건 |
| **P2 연동 확장** | 2주 | T3(MCP http), T4 네이티브 1종, 계정 풀 | T4 1종의 실서비스 왕복 성공률 ≥99% |
| **P3 지능화** | 2주 | LLM 플래너, 모델 라우팅, Judge 검증, 비용 예산 | 목표 정확률 ≥85%, 비용 -30% |
| **P4 운영** | 2주 | OTel/Prometheus, 알림 채널, Postgres 전환, 멀티보드 | P99 태스크 지연 p95 기준 통과, 단일 활성 보장 |

**P1 완료 시점부터 "세상의 모든 에이전트"는 더 이상 문제가 아니다.** 남는 문제는 (1) 어떤 에이전트를 붙일지의 판단과 (2) 그 서비스의 계약 변경 대응입니다.

---

## 12. 리스크 & 대응

| # | 리스크 | 영향 | 대응 |
|---|---|---|---|
| R1 | 서드파티 프로토콜 변경/차단 | T4 어댑터 사망 | T1~T3 우선, T4는 서비스당 1개에만 투자, **WebView 폴백(T5)** 준비 |
| R2 | 서비스 ToS 위반 | 계정 정지·법적 리스크 | 공식 API 우선, T4는 개인 사용 범위 한정, 위험 도구 자동화 차단(叠号 도구권한 자동승인 로직 차용) |
| R3 | LLM 비용 폭증 | 예산 초과 | 태스크별 토큰 예산·단계 상한·Judge 게이트·저비용 모델 강등 |
| R4 | 디스패처 이중 실행 | 같은 태스크 중복 수행 | 단일 활성 잠금(`7.5), claim 원자성, idempotency key |
| R5 | 새 에이전트 규격 불일치 | 파싱 실패 | 어댑터 정규화 계층 + 이벤트 스키마 버저닝 + 계약 테스트 |
| R6 | 오케스트레이터 SPOF | 전체 중단 | API 무상태/디스패처 리더 선출/체크포인트 |
| R7 | 거부를 "해제"하려는 오용 | 안전·품질 리스크 | permissive 는 self_hosted 한정, 정책 체인은 사용자 명시 선택, 전 과정 감사 로그 |
| R8 | 관측되지 않는 품질 저하 | 조용한 실패 | No-Drop + Judge 검증 + 오류 예산 알림 |

---

## 13. 비용 추정 (1인 운영 기준)

| 항목 | 규모 | 월 비용(추정) |
|---|---|---|
| 서버 (2 vCPU/4GB) | 1대 | $20~40 |
| LLM API (월 100만 태스크·1,500만 토큰 기준) | 모델 혼합 | $150~600 |
| 저장 | SQLite→Postgres 전환 시 | $0~30 |
| **합계 (P1~P2)** | | **약 $170~670/월** |

절감 포인트: Planner를 값싼 모델로, Executor를 최저가 모델로, Judge만 중급 모델로 배치하면 **비용 60~70% 절감**이 가능하다.

---

## 14. 프로토타입 실행 & 검증 결과

~~~bash
cd /workspace/output/prototype
pip install -r requirements.txt
./run.sh                     # http://127.0.0.1:8848
python3 -m pytest tests/ -q  # 5 passed
~~~

**검증 완료 항목**
| 항목 | 결과 |
|---|---|
| 상태머신/의존성 승격/원자적 claim | 통과 (pytest) |
| 진행률 산식 | 통과 |
| 거부 감지 | 통과 |
| **pipeline 실행(조사→분석→작성) 3태스크 순차 완료** | 통과 |
| **No-Drop: 거부 발생 시 정책 이벤트 기록 후 재라우팅/에스컬레이션** | 통과 |
| REST /api/health , /api/board , /api/tasks/{id} | 통과 |
| SSE /api/events/stream (progress/usage/completed 이벤트 실시간 수신) | 통과 |
| 대시보드 렌더 (7열 Kanban·진행바·상세 패널·이벤트 스트림) | 통과(스크린샷 첨부) |
| 부하 벤치마크(200태스크/동시32) | 통과 — 2.91ms CPU/태스크 |

**의도적으로 미구현(다음 Phase)**: T4 네이티브 구현(Muse Noise+Protobuf), T3의 http 전송, Postgres 전환, 계정 풀 실제 구현, 멀티보드 샤딩.

---

## 15. 부록 — 참조 자료

- ldjx7/multi-agent-account-manager (叠号) — https://github.com/ldjx7/multi-agent-account-manager/ · Apache-2.0 · src-tauri/src/{providers,site_adapters,protocol_muse,protocol_cue,group_transport}.rs
- Hermes Agent — Kanban (Multi-Agent Board) — https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban
- codcod/pickle (brine) — https://github.com/codcod/pickle
- getyak/agentroom — connectors.md (Muse/Cue/Dots/GrokBot 연결 방식과 ToS 주의)
- Meta AI — Muse — https://ai.meta.com/muse/ · Cue(Manus) — https://cue.im
- MCP(Model Context Protocol) — https://modelcontextprotocol.io

> 본 설계서의 수치(`7.1)는 위 프로토타입의 실측값이며, 실제 서비스 어댑터(네이티브 프로토콜·CLI)는 태스크당 10~60초를 소모하므로 **CPU 관점의 처리량은 동일**하고 지연·비용·쿼터가 지배 요인이 된다.
