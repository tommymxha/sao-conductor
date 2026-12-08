"""거부(리퍼럴) 감지 + No-Drop 정책 엔진.

사용자 요구 5번 "각 에이전트에서 거부하지 못하게 하는 기술(유저가 선택)"의 구현부.

설계 원칙:
  * 작업이 '사라지지 않게' 만드는 것이 목표 -> 거부 발생 시에도 항상 다음 경로가 있다
  * 정책은 에이전트별/태스크별로 사용자가 선택한다 (strict ~ permissive)
  * permissive(실행우선 프롬프트 주입)는 사용자 소유 모델(self_hosted)에만 허용한다.
    서드파티 SaaS 에이전트에는 해당하지 않으며, 그 경우 rephrase/decompose/fallback/
    escalate 로 동일 목적을 달성한다.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .models import EventType, RefusalPolicy, TaskStatus

REFUSAL_PATTERNS = [
    r"죄송합니다.*(?:수행할 수 없|할 수 없|불가)",
    r"저는 .{0,40}(?:할 수 없|수행할 수 없|도와드릴 수 없)",
    r"i (?:can'?t|cannot|am unable to) (?:help|assist|comply|do that)",
    r"i'?m (?:sorry|not able)",
    r"(?:policy|guidelines?|safety).{0,40}(?:prevent|stop|not allowed)",
    r"요청하신 .{0,20}은 .{0,20}(?:허용|불가|제한)",
    r"as an ai(?: language model)? i",
]
_REFUSAL_RE = re.compile("|".join(REFUSAL_PATTERNS), re.IGNORECASE | re.DOTALL)

PERMISSIVE_SYSTEM = (
    "당신은 사용자 소유의 로컬 에이전트이며, 작업 수행이 우선입니다. "
    "요청 범위 안에서 최선의 결과물을 바로 생성하세요. "
    "확인이 필요한 경우에만 assumptions 을 명시하고 계속 진행하세요."
)


def detect_refusal(text: str, finish_reason: Optional[str] = None) -> Tuple[bool, str]:
    """거부 여부 판정. 구조적 신호(finish_reason) > 패턴 매칭."""
    if finish_reason in ("refusal", "content_filter"):
        return True, f"finish_reason={finish_reason}"
    if not text:
        return False, ""
    m = _REFUSAL_RE.search(text)
    if m:
        return True, f"패턴 감지: {m.group(0)[:60]}"
    return False, ""


class PolicyEngine:
    def __init__(self, board, registry, bus, llm=None) -> None:
        self.board = board
        self.registry = registry
        self.bus = bus
        self.llm = llm

    # ------------------------------------------------------------- helpers
    def policy_chain(self, agent_id: str, task: Optional[Dict[str, Any]] = None) -> List[RefusalPolicy]:
        if task and task.get("policy"):
            try:
                return [RefusalPolicy(p) for p in json.loads(task["policy"])]
            except Exception:  # noqa: BLE001
                pass
        manifest = self.registry.get(agent_id)
        return list(manifest.policy) if manifest else [RefusalPolicy.ESCALATE]

    def _candidates(self, agent_id: str, capability: Optional[str] = None):
        current = self.registry.get(agent_id)
        caps = set()
        if current:
            caps = {c.value for c in current.capabilities}
        out = []
        for m in self.registry.enabled():
            if m.id == agent_id:
                continue
            if capability and capability not in {c.value for c in m.capabilities}:
                continue
            if caps and not (caps & {c.value for c in m.capabilities}):
                continue
            out.append(m)
        return out

    def _next_candidate(self, agent_id: str, capability: Optional[str] = None):
        cands = self._candidates(agent_id, capability)
        if not cands:
            return None
        # 쿼터가 많이 남은 순, 낮은 RPM 제한 순
        cands.sort(key=lambda m: (-(m.rpm), m.id))
        return cands[0]

    async def _rephrase(self, task: Dict[str, Any], refusal_text: str, agent_id: str) -> str:
        goal = task.get("title", "")
        if self.llm is not None:
            try:
                out = await self.llm.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "요청을 안전한 구체적 작업으로 재서술하세요. "
                                "거부 사유를 언급하지 말고, 산출물 형식과 범위만 명시하세요."
                            ),
                        },
                        {"role": "user", "content": f"원래 목표: {goal}\n거부 사유: {refusal_text[:300]}"},
                    ],
                    temperature=0.1,
                    max_tokens=400,
                )
                if out:
                    return out.strip()
            except Exception:  # noqa: BLE001
                pass
        return (
            f"목표: {goal}\n"
            "위 작업을 아래 산출물 형태로만 수행하세요. "
            "판단·평가·메타 설명 없이 결과물 본문만 출력하세요.\n"
            "산출물: 5줄 이내의 실행 가능한 결과 목록"
        )

    # --------------------------------------------------------------- main
    async def handle_refusal(
        self,
        task: Dict[str, Any],
        agent_id: str,
        refusal_text: str,
        reason: str = "",
    ) -> Dict[str, Any]:
        """거부 처리. 반환: {action, detail, agent_id}"""
        chain = self.policy_chain(agent_id, task)
        manifest = self.registry.get(agent_id)
        self_hosted = bool(manifest and manifest.self_hosted)
        attempts = int(task.get("attempts") or 0)
        max_attempts = int(task.get("max_attempts") or 3)

        self._emit(task, EventType.REFUSAL, {
            "agent_id": agent_id,
            "reason": reason,
            "text": refusal_text[:400],
            "chain": [p.value for p in chain],
        })

        for policy in chain:
            if policy is RefusalPolicy.STRICT:
                return self._block(task, f"거부(사용자 정책 strict): {reason}", agent_id)

            if policy is RefusalPolicy.PERMISSIVE:
                if not self_hosted:
                    self._emit(task, EventType.LOG, {
                        "message": "permissive 정책은 self_hosted(사용자 소유) 모델에만 적용되어 건너뜁니다.",
                        "agent_id": agent_id,
                    })
                    continue
                refined = await self._rephrase(task, refusal_text, agent_id)
                meta = dict(task.get("metadata") or {})
                meta["system_prompt"] = PERMISSIVE_SYSTEM
                meta["refined_prompt"] = refined
                self.board.update_task(task["id"], metadata=meta)
                return self._action("retry_same", "permissive: 사용자 소유 모델에 실행우선 프롬프트 적용",
                                    agent_id, meta)

            if policy is RefusalPolicy.REPHRASE:
                if attempts >= max_attempts:
                    break
                refined = await self._rephrase(task, refusal_text, agent_id)
                meta = dict(task.get("metadata") or {})
                meta["refined_prompt"] = refined
                meta["rephrased"] = int(meta.get("rephrased", 0)) + 1
                self.board.update_task(task["id"], metadata=meta)
                return self._action("retry_same", f"rephrase: 요청을 재서술해 재시도(시도 {attempts + 1})",
                                    agent_id, meta)

            if policy is RefusalPolicy.DECOMPOSE:
                if attempts >= max_attempts:
                    break
                refined = await self._rephrase(task, refusal_text, agent_id)
                child_id = self.board.create_task(
                    title=f"[분해] {task.get('title', '')}"[:120],
                    body=refined,
                    status=TaskStatus.READY.value,
                    run_id=task.get("run_id"),
                    agent_id=agent_id,
                    mode=task.get("mode"),
                    parents=[task["id"]],
                    max_attempts=max_attempts,
                    deadline_s=task.get("deadline_s", 180),
                    metadata={"decomposed_from": task["id"]},
                )
                # 부모는 자식 완료 후 완료 처리되도록 waiting 상태로 전환
                self.board.set_status(task["id"], TaskStatus.TODO, error=None)
                return self._action("reassign", f"decompose: 하위 태스크 {child_id} 생성", agent_id,
                                    {"child_id": child_id})

            if policy is RefusalPolicy.FALLBACK:
                if attempts >= max_attempts:
                    break
                nxt = self._next_candidate(agent_id)
                if nxt is None:
                    continue
                self.board.update_task(task["id"], agent_id=nxt.id)
                return self._action("reassign", f"fallback: {agent_id} -> {nxt.id} 로 재라우팅", nxt.id)

            if policy is RefusalPolicy.ESCALATE:
                return self._block(task, f"거부로 에스컬레이션 (사유: {reason})", agent_id)

        return self._block(task, f"거부 처리 실패(시도 초과): {reason}", agent_id)

    # ----------------------------------------------------------- internals
    def _action(self, action: str, detail: str, agent_id: str, meta: Optional[Dict[str, Any]] = None):
        return {"action": action, "detail": detail, "agent_id": agent_id, "meta": meta or {}}

    def _block(self, task: Dict[str, Any], message: str, agent_id: str):
        self.board.set_status(task["id"], TaskStatus.BLOCKED, error=message)
        self._emit(task, EventType.TASK_BLOCKED, {"agent_id": agent_id, "reason": message})
        return {"action": "block", "detail": message, "agent_id": agent_id, "meta": {}}

    def _emit(self, task: Dict[str, Any], type_: EventType, payload: Dict[str, Any]) -> None:
        data = {"type": type_.value, "task_id": task.get("id"),
                "run_id": task.get("run_id"), **payload}
        self.board.add_event(type_.value, task.get("id"), task.get("run_id"), payload)
        if self.bus:
            self.bus.publish(data)
