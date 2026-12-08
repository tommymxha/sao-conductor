"""FastAPI 서버: REST + SSE + 정적 대시보드."""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .board import Board
from .config import Settings, load_settings
from .dispatcher import Dispatcher
from .events import EventBus
from .llm import LLMClient
from .models import AgentManifest, EventType, RefusalPolicy, TaskStatus
from .orchestrator import Orchestrator
from .planner import Planner
from .policy import PolicyEngine
from .registry import AgentRegistry

POLICY_DOCS = [
    {"id": "strict", "label": "거부 그대로 중단",
     "desc": "거부 시 즉시 blocked 처리하고 사용자에게 보고합니다. 서드파티 ToS 준수."},
    {"id": "rephrase", "label": "재서술 후 재시도",
     "desc": "거부 사유를 참고해 안전하게 구체화한 요청으로 같은 에이전트에 재시도합니다."},
    {"id": "decompose", "label": "하위 작업으로 분해",
     "desc": "거부된 작업을 더 작은 단위로 쪼개어 후속 태스크로 만들어 진행을 이어갑니다."},
    {"id": "fallback", "label": "대체 에이전트로 라우팅",
     "desc": "같은 capability를 가진 다른 에이전트(쿼터·가용성 기반)로 재라우팅합니다."},
    {"id": "escalate", "label": "사람에게 에스컬레이션",
     "desc": "blocked 처리 후 알림을 보내 사람이 개입하도록 합니다."},
    {"id": "permissive", "label": "실행우선 모드 (사용자 소유 모델 전용)",
     "desc": "self_hosted(로컬/자체 운영) 모델에만 '작업 수행 우선' 시스템 프롬프트를 주입합니다."},
]


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or load_settings()
    board = Board(settings.db_path)
    registry = AgentRegistry(settings.manifest_path)
    bus = EventBus()

    llm: Optional[LLMClient] = None
    if settings.llm_enabled:
        llm = LLMClient(settings.llm_base_url, settings.llm_api_key, settings.llm_model)

    policy = PolicyEngine(board, registry, bus, llm)
    planner = Planner(registry, llm)
    orchestrator = Orchestrator(settings, board, registry, bus, planner, policy)
    dispatcher = Dispatcher(settings, board, registry, bus, policy, orchestrator)

    app = FastAPI(title="SAO - SuperAgent Orchestrator", version="0.1.0")
    # CORS: Cloudflare Pages(정적) 에서 별도 백엔드 API 를 호출할 때 필수
    _cors = os.environ.get("SAO_CORS_ORIGINS", "*")
    _origins = [o.strip() for o in _cors.split(",") if o.strip()] or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.saos = {
        "settings": settings, "board": board, "registry": registry, "bus": bus,
        "planner": planner, "orchestrator": orchestrator, "dispatcher": dispatcher,
        "policy": policy, "llm": llm, "started_at": time.time(),
    }

    web_dir = os.path.abspath(settings.web_dir)
    if os.path.isdir(web_dir):
        app.mount("/assets", StaticFiles(directory=web_dir), name="assets")

    @app.on_event("startup")
    async def _startup() -> None:
        await dispatcher.start()

    @app.on_event("shutdown")
    async def _shutdown() -> None:
        await dispatcher.stop()

    # ------------------------------------------------------------- pages
    @app.get("/")
    async def index() -> Any:
        path = os.path.join(web_dir, "index.html")
        if os.path.exists(path):
            return FileResponse(path)
        return JSONResponse({"detail": "web/index.html not found"}, status_code=404)

    # ------------------------------------------------------------ health
    @app.get("/api/health")
    async def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "uptime_s": round(time.time() - app.state.saos["started_at"], 1),
            "agents": len(registry.enabled()),
            "llm_planner": bool(llm),
            "db": settings.db_path,
        }

    @app.get("/api/board")
    async def snapshot() -> Dict[str, Any]:
        return board.snapshot(settings.board)

    @app.get("/api/policies")
    async def policies() -> List[Dict[str, Any]]:
        return POLICY_DOCS

    # ------------------------------------------------------------ agents
    @app.get("/api/agents")
    async def list_agents() -> List[Dict[str, Any]]:
        return registry.describe()

    @app.post("/api/agents")
    async def upsert_agent(payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            manifest = AgentManifest(**payload)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        registry.upsert(manifest)
        bus.publish({"type": EventType.LOG.value, "message": f"agent registered: {manifest.id}"})
        return {"ok": True, "id": manifest.id}

    @app.delete("/api/agents/{agent_id}")
    async def delete_agent(agent_id: str) -> Dict[str, Any]:
        return {"ok": registry.remove(agent_id)}

    @app.post("/api/agents/reload")
    async def reload_agents() -> Dict[str, Any]:
        return {"ok": True, "loaded": registry.reload()}

    # -------------------------------------------------------------- runs
    @app.post("/api/runs")
    async def create_run(payload: Dict[str, Any]) -> Dict[str, Any]:
        goal = (payload.get("goal") or "").strip()
        if not goal:
            raise HTTPException(status_code=400, detail="goal 이 필요합니다")
        mode = payload.get("mode") or "pipeline"
        agents = payload.get("agents") or None
        policy = payload.get("policy") or None
        res = await orchestrator.start_run(goal, mode, agents, policy)
        return res

    @app.get("/api/runs")
    async def list_runs() -> List[Dict[str, Any]]:
        return board.list_runs()

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> Dict[str, Any]:
        run = board.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="run 없음")
        tasks = board.list_tasks(run_id=run_id)
        progress = 0.0
        if tasks:
            progress = sum(float(t.get("progress") or 0) for t in tasks) / len(tasks)
        return {"run": run, "tasks": tasks, "progress": round(progress, 1)}

    @app.post("/api/runs/{run_id}/synthesize")
    async def synthesize(run_id: str) -> Dict[str, Any]:
        summary = await orchestrator.synthesize(run_id)
        return {"run_id": run_id, "summary": summary}

    # ------------------------------------------------------------- tasks
    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str) -> Dict[str, Any]:
        task = board.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="task 없음")
        return {
            "task": task,
            "comments": board.list_comments(task_id),
            "events": board.list_events(task_id),
            "links": board.links(task_id),
        }

    @app.post("/api/tasks/{task_id}/comment")
    async def add_comment(task_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = (payload.get("body") or "").strip()
        if not body:
            raise HTTPException(status_code=400, detail="body 가 필요합니다")
        author = payload.get("author") or "user"
        cid = board.add_comment(task_id, author, body)
        board.add_event(EventType.TASK_COMMENT.value, task_id, None, {"author": author, "body": body})
        bus.publish({"type": EventType.TASK_COMMENT.value, "task_id": task_id,
                     "author": author, "body": body})
        return {"ok": True, "id": cid}

    @app.post("/api/tasks/{task_id}/move")
    async def move_task(task_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        status = payload.get("status")
        try:
            st = TaskStatus(status)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"알 수 없는 상태: {status}") from exc
        board.set_status(task_id, st)
        bus.publish({"type": EventType.TASK_STATUS.value, "task_id": task_id, "status": st.value})
        return {"ok": True, "status": st.value}

    # -------------------------------------------------------------- events
    @app.get("/api/events/stream")
    async def stream(request: Request) -> StreamingResponse:
        q = bus.subscribe()

        async def gen():
            try:
                yield "retry: 2000\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            finally:
                bus.unsubscribe(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                     "Connection": "keep-alive"},
        )

    # 정적 루트 마운트 — Cloudflare Pages 배포용.
    # (API 라우트가 먼저 오도록 반드시 마지막에 등록)
    if os.path.isdir(web_dir):
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

    return app


app = create_app()
