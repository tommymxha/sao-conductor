"""오케스트레이터: 목표 -> 실행 -> 합성."""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from .models import EventType, TaskStatus


class Orchestrator:
    def __init__(self, settings, board, registry, bus, planner, policy) -> None:
        self.settings = settings
        self.board = board
        self.registry = registry
        self.bus = bus
        self.planner = planner
        self.policy = policy

    # ------------------------------------------------------------- run 생성
    async def start_run(self, goal: str, mode: str = "pipeline",
                        agent_ids: Optional[List[str]] = None,
                        policy: Optional[List[str]] = None,
                        context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        run_id = self.board.create_run(goal, mode, self.settings.board,
                                       {"agents": agent_ids or [], "policy": policy or []})
        self.bus.publish({"type": EventType.RUN_CREATED.value, "run_id": run_id, "goal": goal,
                          "mode": mode})
        specs = await self.planner.plan(goal, mode, agent_ids, context)
        if not specs:
            self.board.update_run(run_id, status="failed",
                                  metadata={"error": "사용 가능한 에이전트가 없습니다"})
            return {"run_id": run_id, "tasks": [], "error": "사용 가능한 에이전트가 없습니다"}

        ids: List[str] = []
        for i, spec in enumerate(specs):
            parent_ids = [ids[p] for p in spec.parents if 0 <= p < len(ids)]
            status = TaskStatus.READY.value if not parent_ids else TaskStatus.TODO.value
            task_id = self.board.create_task(
                title=spec.title,
                body=spec.body,
                status=status,
                run_id=run_id,
                agent_id=spec.agent_id,
                mode=mode,
                parents=parent_ids,
                priority=spec.priority,
                steps_total=spec.steps_total,
                deadline_s=spec.deadline_s,
                policy=json.dumps(policy) if policy else None,
                metadata={"role": spec.role, "capability": spec.capability},
            )
            ids.append(task_id)
            self.bus.publish({"type": EventType.TASK_CREATED.value, "task_id": task_id,
                              "run_id": run_id, "title": spec.title, "agent_id": spec.agent_id,
                              "status": status})
        self.board.add_event(EventType.RUN_CREATED.value, None, run_id, {"tasks": ids})
        return {"run_id": run_id, "tasks": ids}

    # ------------------------------------------------------------- 합성
    async def synthesize(self, run_id: str) -> str:
        run = self.board.get_run(run_id)
        if not run:
            return ""
        tasks = [t for t in self.board.list_tasks(run_id=run_id)
                 if t["status"] in (TaskStatus.DONE.value, TaskStatus.REVIEW.value)]
        blocks = [
            f"## {t['title']} (에이전트: {t.get('agent_id')})\n{t.get('result') or ''}"
            for t in tasks
        ]
        if self.policy.llm is not None:
            try:
                out = await self.policy.llm.chat(
                    [
                        {"role": "system", "content": "여러 에이전트 결과물을 하나의 최종 보고서로 통합하세요."},
                        {"role": "user", "content": f"원래 목표: {run['goal']}\n\n" + "\n\n".join(blocks)},
                    ],
                    temperature=0.2,
                    max_tokens=1200,
                )
                if out:
                    return out
            except Exception:  # noqa: BLE001
                pass
        return "\n\n".join(blocks) or "(결과 없음)"
