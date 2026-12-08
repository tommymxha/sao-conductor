"""플래너: 사용자 목표 -> 태스크 DAG.

LLM 플래너(OpenAI 호환)를 우선 사용하고, 키가 없거나 실패하면
규칙 기반 휴리스틱으로 동일한 형태의 DAG를 생성한다(오프라인 데모 가능).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .models import AgentManifest, Capability

ROLE_CAPABILITY = {
    "research": Capability.RESEARCH,
    "explore": Capability.RESEARCH,
    "collect": Capability.RESEARCH,
    "analyze": Capability.REASONING,
    "analysis": Capability.REASONING,
    "plan": Capability.REASONING,
    "code": Capability.CODE,
    "implement": Capability.CODE,
    "build": Capability.CODE,
    "write": Capability.WRITING,
    "draft": Capability.WRITING,
    "summarize": Capability.WRITING,
    "review": Capability.REASONING,
    "critique": Capability.REASONING,
}

PIPELINE_ROLES = [
    ("research", "조사·수집"),
    ("analyze", "분석·구조화"),
    ("write", "작성·최종안"),
]


@dataclass
class TaskSpec:
    title: str
    body: str
    agent_id: str
    role: str = ""
    parents: List[int] = field(default_factory=list)   # 선행 TaskSpec 인덱스
    steps_total: int = 3
    priority: int = 50
    deadline_s: float = 180.0
    capability: str = Capability.CHAT.value


class Planner:
    def __init__(self, registry, llm=None) -> None:
        self.registry = registry
        self.llm = llm

    # ------------------------------------------------------------ selection
    def _pool(self, agent_ids: Optional[List[str]]) -> List[AgentManifest]:
        if agent_ids:
            picked = [self.registry.get(a) for a in agent_ids]
            picked = [p for p in picked if p]
            if picked:
                return picked
        return self.registry.enabled()

    def _pick(self, pool: List[AgentManifest], capability: Capability) -> Optional[AgentManifest]:
        for m in pool:
            if capability in m.capabilities:
                return m
        return pool[0] if pool else None

    # ---------------------------------------------------------------- plan
    async def plan(self, goal: str, mode: str = "pipeline",
                    agent_ids: Optional[List[str]] = None,
                    context: Optional[Dict[str, Any]] = None) -> List[TaskSpec]:
        if self.llm is not None:
            try:
                specs = await self._llm_plan(goal, mode, agent_ids, context or {})
                if specs:
                    return specs
            except Exception:  # noqa: BLE001
                pass
        return self._heuristic_plan(goal, mode, agent_ids)

    def _heuristic_plan(self, goal: str, mode: str,
                        agent_ids: Optional[List[str]]) -> List[TaskSpec]:
        pool = self._pool(agent_ids)
        if not pool:
            return []
        specs: List[TaskSpec] = []

        if mode == "fanout":
            for m in pool:
                specs.append(
                    TaskSpec(
                        title=f"[병렬] {goal[:80]}",
                        body=f"독립적으로 '{goal}' 에 대한 관점을 조사해 요약해 주세요.\n"
                             "최종 결과만 간결하게 출력하세요.",
                        agent_id=m.id,
                        role="research",
                        steps_total=3,
                        capability=Capability.CHAT.value,
                    )
                )
            return specs

        if mode == "voting":
            for m in pool:
                specs.append(
                    TaskSpec(
                        title=f"[투표-후보] {goal[:80]}",
                        body=f"'{goal}' 에 대한 해안을 조사하고 근거를 정리하세요.",
                        agent_id=m.id,
                        role="research",
                        steps_total=3,
                        capability=Capability.CHAT.value,
                    )
                )
            judge = self._pick(pool, Capability.REASONING)
            specs.append(
                TaskSpec(
                    title=f"[집계] {goal[:80]}",
                    body="모든 후보 결과의 장단점을 비교해 최종 추천안 1개를 선택하고 근거를 요약하세요.",
                    agent_id=judge.id if judge else pool[0].id,
                    role="analyze",
                    parents=list(range(len(specs))),
                    steps_total=2,
                    priority=60,
                    capability=Capability.REASONING.value,
                )
            )
            return specs

        if mode == "review":
            impl = self._pick(pool, Capability.CODE) or pool[0]
            rev = self._pick([m for m in pool if m.id != impl.id] or pool, Capability.REASONING)
            specs.append(
                TaskSpec(
                    title=f"[구현] {goal[:80]}",
                    body=f"다음 작업의 산출물을 생성하세요: {goal}",
                    agent_id=impl.id,
                    role="implement",
                    steps_total=4,
                    capability=Capability.CODE.value,
                )
            )
            specs.append(
                TaskSpec(
                    title=f"[리뷰] {goal[:80]}",
                    body="완료된 산출물을 검토하고 결함·누락을 구체적으로 지적하세요. 승인 시 '승인'으로 시작하세요.",
                    agent_id=rev.id if rev else impl.id,
                    role="review",
                    parents=[0],
                    steps_total=2,
                    capability=Capability.REASONING.value,
                )
            )
            specs.append(
                TaskSpec(
                    title=f"[보정] {goal[:80]}",
                    body="리뷰 지적사항을 반영해 최종본을 작성하세요.",
                    agent_id=impl.id,
                    role="write",
                    parents=[1],
                    steps_total=2,
                    capability=Capability.WRITING.value,
                )
            )
            return specs

        if mode == "a2a":
            for i, m in enumerate(pool):
                specs.append(
                    TaskSpec(
                        title=f"[A2A {i + 1}/{len(pool)}] {goal[:80]}",
                        body=(
                            f"이전 단계 에이전트의 결과물을 이어받아 다음 단계로 넘기세요.\n"
                            f"단계: {i + 1}/{len(pool)} · 담당: {m.name}\n목표: {goal}"
                        ),
                        agent_id=m.id,
                        role=["research", "analyze", "write"][i % 3],
                        parents=[i - 1] if i > 0 else [],
                        steps_total=3,
                        capability=Capability.CHAT.value,
                    )
                )
            return specs

        # default: pipeline
        for i, (role, label) in enumerate(PIPELINE_ROLES):
            m = self._pick(pool, ROLE_CAPABILITY.get(role, Capability.CHAT))
            if not m:
                continue
            specs.append(
                TaskSpec(
                    title=f"[{i + 1}. {label}] {goal[:80]}",
                    body=(
                        f"단계 {i + 1}/{len(PIPELINE_ROLES)} ({label}) 담당자: {m.name}\n"
                        f"목표: {goal}\n"
                        "다음 단계를 위해 근거와 함께 간결하게 정리하세요."
                    ),
                    agent_id=m.id,
                    role=role,
                    parents=[i - 1] if i > 0 else [],
                    steps_total=3,
                    capability=ROLE_CAPABILITY.get(role, Capability.CHAT).value,
                )
            )
        return specs

    async def _llm_plan(self, goal: str, mode: str, agent_ids: Optional[List[str]],
                        context: Dict[str, Any]) -> List[TaskSpec]:
        pool = self._pool(agent_ids)
        roster = [{"id": m.id, "name": m.name, "caps": [c.value for c in m.capabilities]}
                  for m in pool]
        schema_hint = {
            "tasks": [
                {
                    "title": "짧은 제목",
                    "body": "에이전트에게 전달할 지시문",
                    "agent_id": "위 roster 의 id",
                    "depends_on": [0],
                    "steps_total": 3,
                }
            ]
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "목표를 실행 가능한 태스크 DAG로 분해하세요. "
                    "mode 에 맞는 병렬/직렬 구조를 쓰고, JSON 만 출력하세요."
                ),
            },
            {
                "role": "user",
                "content": f"목표: {goal}\nmode: {mode}\n사용가능 에이전트: {json.dumps(roster, ensure_ascii=False)}\n"
                           f"스키마: {json.dumps(schema_hint, ensure_ascii=False)}",
            },
        ]
        obj = await self.llm.chat_json(messages, temperature=0.1, max_tokens=1500)
        tasks = obj.get("tasks") or []
        specs: List[TaskSpec] = []
        for t in tasks:
            agent_id = t.get("agent_id")
            if agent_id not in {m.id for m in pool}:
                agent_id = pool[0].id
            specs.append(
                TaskSpec(
                    title=str(t.get("title") or goal)[:120],
                    body=str(t.get("body") or goal),
                    agent_id=agent_id,
                    role=str(t.get("role") or ""),
                    parents=[int(i) for i in (t.get("depends_on") or []) if isinstance(i, int)],
                    steps_total=int(t.get("steps_total") or 3),
                    priority=int(t.get("priority") or 50),
                    capability=Capability.CHAT.value,
                )
            )
        return specs
