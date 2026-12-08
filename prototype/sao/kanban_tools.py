"""에이전트에 노출되는 kanban_* 도구 세트 (Hermes 모델).

모델은 CLI 를 직접 호출하지 않고 '도구 호출'로 보드를 조작한다.
CLI/대시보드/모델 셋이 모두 같은 board 레이어를 지나므로 읽기视图이 어긋나지 않는다.
"""
from __future__ import annotations

from typing import Any, Dict, List

from .models import TaskStatus

KANBAN_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "kanban_comment",
            "description": "진행 상황을 카드에 남긴다. (완료 전에도 중간 마일스톤 공유)",
            "parameters": {
                "type": "object",
                "properties": {"body": {"type": "string"}},
                "required": ["body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kanban_heartbeat",
            "description": "작업이 진행 중임을 알리고 마감 시간을 갱신한다.",
            "parameters": {"type": "object", "properties": {"note": {"type": "string"}}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kanban_complete",
            "description": "작업을 완료 처리하고 결과를 남긴다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "result": {"type": "string"},
                    "metadata": {"type": "object"},
                },
                "required": ["result"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kanban_block",
            "description": "사람의 판단이 필요한 지점에서 작업을 멈춘다.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": ["reason"],
            },
        },
    },
]


class KanbanToolExecutor:
    """어댑터가 낸 TOOL 이벤트를 보드에 반영."""

    def __init__(self, board, bus) -> None:
        self.board = board
        self.bus = bus

    def handle(self, task_id: str, run_id: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        args = args or {}
        if name == "kanban_comment":
            body = str(args.get("body") or "")
            self.board.add_comment(task_id, "agent", body)
            self.board.update_task(task_id, progress_note=body[:200])
            self._emit(task_id, run_id, "task.comment", {"author": "agent", "body": body})
            return {"ok": True, "action": "comment"}
        if name == "kanban_heartbeat":
            note = str(args.get("note") or "")
            self.board.heartbeat(task_id, note)
            self._emit(task_id, run_id, "task.progress", {"note": note})
            return {"ok": True, "action": "heartbeat"}
        if name == "kanban_complete":
            result = str(args.get("result") or "")
            self.board.set_status(task_id, TaskStatus.DONE, result=result, progress=100.0)
            self._emit(task_id, run_id, "task.completed", {"result": result[:400]})
            return {"ok": True, "action": "complete"}
        if name == "kanban_block":
            reason = str(args.get("reason") or "")
            self.board.set_status(task_id, TaskStatus.BLOCKED, error=reason)
            self._emit(task_id, run_id, "task.blocked", {"reason": reason})
            return {"ok": True, "action": "block"}
        return {"ok": False, "error": f"unknown tool {name}"}

    def _emit(self, task_id: str, run_id: str, type_: str, payload: Dict[str, Any]) -> None:
        self.board.add_event(type_, task_id, run_id, payload)
        if self.bus:
            self.bus.publish({"type": type_, "task_id": task_id, "run_id": run_id, **payload})
