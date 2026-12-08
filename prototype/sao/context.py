"""워커 컨텍스트 조립.

Hermes의 '## Parent task results' 컨텍스트 핸드오프를 그대로 모사:
완료된 부모 카드의 summary + metadata 를 자식 워커 프롬프트에 주입한다.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List


def build_worker_context(board, task: Dict[str, Any]) -> Dict[str, Any]:
    parents: List[Dict[str, Any]] = []
    for pid in task.get("parents") or []:
        p = board.get_task(pid)
        if not p:
            continue
        parents.append(
            {
                "id": p["id"],
                "title": p.get("title"),
                "status": p.get("status"),
                "result": (p.get("result") or "")[:4000],
                "metadata": p.get("metadata") or {},
            }
        )
    comments = [
        {"author": c["author"], "body": c["body"], "at": c["created_at"]}
        for c in board.list_comments(task["id"])
    ]
    return {"parents": parents, "comments": comments, "board": task.get("board")}


def compose_prompt(task: Dict[str, Any], ctx: Dict[str, Any]) -> str:
    parts: List[str] = [f"# 작업: {task.get('title', '')}"]
    if task.get("body"):
        parts.append(task["body"])
    if ctx["parents"]:
        parts.append("## Parent task results")
        for p in ctx["parents"]:
            parts.append(f"### {p['id']} ({p['status']}) {p['title']}")
            if p["result"]:
                parts.append(p["result"])
            if p["metadata"]:
                parts.append("_metadata_: " + json.dumps(p["metadata"], ensure_ascii=False))
    if ctx["comments"]:
        parts.append("## Comment thread")
        for c in ctx["comments"]:
            parts.append(f"- [{c['author']}] {c['body']}")
    parts.append("## 완료 조건")
    parts.append(
        "카드를 완료 처리(kanban_complete)하기 전에 결과물이 요구사항을 충족하는지 확인하세요. "
        "중간 진행 상황이 있으면 kanban_comment로 남기세요."
    )
    return "\n\n".join(parts)
