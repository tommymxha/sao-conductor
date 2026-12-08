"""디스패처: 보드 태스크를 에이전트 실행으로 연결.

Hermes 디스패처의 핵심 동작을 차용:
  * N초 주기 틱: 스테일 클레임 회수 -> crashed 워커 회수 -> todo->ready 승격 ->
    원자적 claim -> 워커 스폰
  * 연속 스폰 실패 failure_limit 초과 시 자동 blocked
  * 워커는 heartbeat 로 생존 신호를 보냄
  * 여러 워커가 같은 파일을 다룰 때 'hotspot' 코멘트 규약
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List, Optional

from .adapters.base import AgentError, AgentRateLimited
from .context import build_worker_context, compose_prompt
from .kanban_tools import KANBAN_TOOLS, KanbanToolExecutor
from .models import AgentEventType, AgentRequest, EventType, TaskStatus


def compute_progress(task: Dict[str, Any]) -> float:
    status = task.get("status")
    if status == TaskStatus.DONE.value:
        return 100.0
    parts: List[float] = []
    steps_total = task.get("steps_total") or 0
    if steps_total:
        parts.append(min(1.0, (task.get("steps_done") or 0) / steps_total))
    budget = task.get("budget_tokens") or 0
    if budget:
        parts.append(min(1.0, (task.get("used_tokens") or 0) / budget))
    if task.get("deadline_s") and task.get("started_at"):
        elapsed = time.time() - task["started_at"]
        parts.append(min(1.0, elapsed / float(task["deadline_s"])))
    floor = {
        TaskStatus.TRIAGE.value: 0.0,
        TaskStatus.TODO.value: 5.0,
        TaskStatus.READY.value: 10.0,
        TaskStatus.RUNNING.value: 15.0,
        TaskStatus.BLOCKED.value: 50.0,
        TaskStatus.REVIEW.value: 85.0,
    }.get(status, 0.0)
    if not parts:
        return floor
    return max(floor, min(99.0, floor + (99.0 - floor) * (sum(parts) / len(parts))))


class Dispatcher:
    def __init__(self, settings, board, registry, bus, policy, orchestrator=None) -> None:
        self.settings = settings
        self.board = board
        self.registry = registry
        self.bus = bus
        self.policy = policy
        self.orchestrator = orchestrator
        self.tools = KanbanToolExecutor(board, bus)
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._workers: Dict[str, asyncio.Task] = {}
        self._per_agent: Dict[str, int] = {}

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._loop())
        self.bus.publish({"type": EventType.LOG.value, "message": "dispatcher started"})

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
        for w in list(self._workers.values()):
            w.cancel()
        await asyncio.sleep(0)

    async def _loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                self.bus.publish({"type": EventType.LOG.value, "message": f"dispatcher error: {exc}"})
            await asyncio.sleep(self.settings.tick_seconds)

    # ----------------------------------------------------------------- tick
    async def _tick(self) -> None:
        self._reclaim_stale()
        promoted = self.board.promote_ready()
        for tid in promoted:
            self.bus.publish({"type": EventType.TASK_STATUS.value, "task_id": tid,
                              "status": TaskStatus.READY.value})
        capacity = self.settings.max_concurrency - len(self._workers)
        if capacity <= 0:
            return
        ready = [t for t in self.board.list_tasks()
                 if t["status"] == TaskStatus.READY.value]
        ready.sort(key=lambda t: (-(t.get("priority") or 0), t.get("created_at") or 0))
        for task in ready:
            if capacity <= 0:
                break
            agent_id = task.get("agent_id")
            if agent_id and self._per_agent.get(agent_id, 0) >= self.settings.max_per_agent:
                continue
            if self.board.claim(task["id"], task.get("run_id") or ""):
                capacity -= 1
                self._per_agent[agent_id] = self._per_agent.get(agent_id, 0) + 1
                w = asyncio.create_task(self._worker(task["id"], task.get("run_id") or ""))
                self._workers[task["id"]] = w
                w.add_done_callback(lambda _t, tid=task["id"], aid=agent_id: self._worker_done(tid, aid))

    def _worker_done(self, task_id: str, agent_id: Optional[str]) -> None:
        self._workers.pop(task_id, None)
        if agent_id:
            self._per_agent[agent_id] = max(0, self._per_agent.get(agent_id, 0) - 1)

    def _reclaim_stale(self) -> None:
        ttl = self.settings.claim_ttl
        for t in self.board.list_tasks():
            if t["status"] != TaskStatus.RUNNING.value:
                continue
            hb = t.get("heartbeat_at") or t.get("started_at") or 0
            if time.time() - hb > ttl:
                attempts = int(t.get("attempts") or 0)
                max_attempts = int(t.get("max_attempts") or self.settings.max_attempts)
                if attempts >= max_attempts:
                    self.board.set_status(t["id"], TaskStatus.BLOCKED,
                                          error=f"heartbeat 만료({int(ttl)}초 무응답) · 시도 {attempts}")
                    self.bus.publish({"type": EventType.TASK_BLOCKED.value, "task_id": t["id"],
                                      "reason": "heartbeat timeout"})
                else:
                    self.board.set_status(t["id"], TaskStatus.READY)
                    self.bus.publish({"type": EventType.TASK_STATUS.value, "task_id": t["id"],
                                      "status": TaskStatus.READY.value, "reason": "reclaimed"})

    # --------------------------------------------------------------- worker
    async def _worker(self, task_id: str, run_id: str) -> None:
        task = self.board.get_task(task_id)
        if not task:
            return
        agent_id = task.get("agent_id")
        manifest = self.registry.get(agent_id) if agent_id else None
        adapter = self.registry.adapter(agent_id) if agent_id else None
        if not manifest or not adapter:
            self.board.set_status(task_id, TaskStatus.BLOCKED, error=f"알 수 없는 에이전트: {agent_id}")
            return

        ctx = build_worker_context(self.board, task)
        meta = task.get("metadata") or {}
        prompt = meta.get("refined_prompt") or compose_prompt(task, ctx)
        system = meta.get("system_prompt")

        req = AgentRequest(
            task_id=task_id,
            prompt=prompt,
            system=system,
            context=ctx,
            deadline_s=float(task.get("deadline_s") or 180),
            max_steps=int(task.get("steps_total") or 3),
            tools=KANBAN_TOOLS if manifest.kind.value in ("openai_api", "cli") else [],
        )

        text_parts: List[str] = []
        refusal_text = ""
        usage_in = 0
        usage_out = 0
        steps = 0
        try:
            async for ev in adapter.send(req):
                if ev.type is AgentEventType.DELTA:
                    text_parts.append(ev.text)
                    steps += 1
                    self._bump_progress(task_id, steps)
                elif ev.type is AgentEventType.STEP:
                    self.board.update_task(task_id, progress_note=ev.text[:200])
                    self.bus.publish({"type": EventType.AGENT_EVENT.value, "task_id": task_id,
                                      "agent_id": agent_id, "text": ev.text})
                elif ev.type is AgentEventType.TOOL:
                    res = self.tools.handle(task_id, run_id, ev.text, ev.data.get("arguments") or {})
                    self.bus.publish({"type": EventType.AGENT_EVENT.value, "task_id": task_id,
                                      "agent_id": agent_id, "tool": ev.text, "result": res})
                    if res.get("action") == "complete":
                        text_parts.append(ev.data.get("arguments", {}).get("result", ""))
                        return
                    if res.get("action") == "block":
                        return
                elif ev.type is AgentEventType.REFUSAL:
                    refusal_text = ev.text or "거부 응답"
                    break
                elif ev.type is AgentEventType.USAGE:
                    usage_in = int(ev.data.get("input_tokens") or usage_in)
                    usage_out = int(ev.data.get("output_tokens") or usage_out)
                elif ev.type is AgentEventType.ERROR:
                    raise AgentError(ev.text or "어댑터 오류")

            if refusal_text:
                await self._handle_refusal(task, agent_id, refusal_text)
                return

            result = "".join(text_parts).strip() or "(빈 결과)"
            self.board.update_task(task_id, used_tokens=usage_in + usage_out,
                                   steps_done=steps, result=result)
            self._record_usage(manifest, usage_in, usage_out)
            next_status = TaskStatus.REVIEW if task.get("mode") == "review" else TaskStatus.DONE
            self.board.set_status(task_id, next_status, progress=100.0 if next_status is TaskStatus.DONE
                                  else 92.0)
            self.board.add_event(EventType.TASK_COMPLETED.value, task_id, run_id,
                                 {"agent_id": agent_id, "chars": len(result)})
            self.bus.publish({"type": EventType.TASK_COMPLETED.value, "task_id": task_id,
                              "run_id": run_id, "agent_id": agent_id, "status": next_status.value})
        except AgentRateLimited as exc:
            self._cooldown(manifest, str(exc))
            self._fail(task, agent_id, f"rate limited: {exc}", run_id, retry=True)
        except asyncio.CancelledError:
            self.board.set_status(task_id, TaskStatus.READY)
            raise
        except Exception as exc:  # noqa: BLE001
            self._fail(task, agent_id, str(exc), run_id, retry=True)

    def _bump_progress(self, task_id: str, steps: int) -> None:
        t = self.board.get_task(task_id)
        if not t:
            return
        t["steps_done"] = steps
        p = compute_progress(t)
        self.board.update_task(task_id, steps_done=steps, progress=p,
                               eta_seconds=max(0.0, float(t.get("deadline_s") or 180) * (1 - p / 100.0)))
        self.bus.publish({"type": EventType.TASK_PROGRESS.value, "task_id": task_id,
                          "progress": p, "steps": steps})

    def _record_usage(self, manifest, usage_in: int, usage_out: int) -> None:
        if not usage_in and not usage_out:
            return
        cost = (usage_in / 1000.0) * manifest.cost_in_per_1k + (usage_out / 1000.0) * manifest.cost_out_per_1k
        q = self.board.get_quota(manifest.id) or {"remaining": 0, "total": 0, "account_id": ""}
        self.board.set_quota(manifest.id,
                             max(0.0, float(q.get("remaining") or 0) - (usage_in + usage_out) / 1000.0),
                             float(q.get("total") or 0), q.get("account_id") or "")
        self.bus.publish({"type": EventType.QUOTA.value, "agent_id": manifest.id,
                          "cost": cost, "input_tokens": usage_in, "output_tokens": usage_out})

    def _cooldown(self, manifest, reason: str) -> None:
        self.board.set_quota(manifest.id, 0.0, 0.0, cooldown_until=time.time() + 60)
        self.bus.publish({"type": EventType.QUOTA.value, "agent_id": manifest.id,
                          "cooldown_until": time.time() + 60, "reason": reason})

    async def _handle_refusal(self, task: Dict[str, Any], agent_id: str, refusal_text: str) -> None:
        decision = await self.policy.handle_refusal(task, agent_id, refusal_text, "agent refusal")
        self.bus.publish({"type": EventType.POLICY_ACTION.value, "task_id": task["id"],
                          "agent_id": agent_id, **decision})
        action = decision.get("action")
        if action == "retry_same":
            self.board.set_status(task["id"], TaskStatus.READY)
        elif action == "reassign":
            self.board.set_status(task["id"], TaskStatus.READY)
        elif action == "block":
            pass  # policy engine 이 blocked 처리 완료

    def _fail(self, task: Dict[str, Any], agent_id: Optional[str], error: str,
              run_id: str, retry: bool = False) -> None:
        attempts = int(task.get("attempts") or 0)
        max_attempts = int(task.get("max_attempts") or self.settings.max_attempts)
        if retry and attempts < max_attempts:
            self.board.set_status(task["id"], TaskStatus.READY, error=error)
            status = TaskStatus.READY.value
        else:
            self.board.set_status(task["id"], TaskStatus.BLOCKED, error=error)
            status = TaskStatus.BLOCKED.value
            self.bus.publish({"type": EventType.TASK_BLOCKED.value, "task_id": task["id"],
                              "run_id": run_id, "reason": error})
        self.board.add_event(EventType.TASK_FAILED.value, task["id"], run_id,
                             {"agent_id": agent_id, "error": error, "attempts": attempts})
        self.bus.publish({"type": EventType.TASK_STATUS.value, "task_id": task["id"],
                          "run_id": run_id, "status": status, "error": error})
