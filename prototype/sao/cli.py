"""sao CLI - 사람이 보드를 조작하는 전면(模型은 도구 세트로 동일 API 사용)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List

from .board import Board
from .config import load_settings
from .models import TaskStatus


def cmd_board(args) -> int:
    board = Board(args.db)
    if args.action == "list":
        for t in board.list_tasks():
            bar = "#" * int((t.get("progress") or 0) / 10)
            print(f"{t['id']:>16}  {t['status']:<8} {t.get('agent_id') or '-':<14} "
                  f"{int(t.get('progress') or 0):>3}% {bar:<10} {t['title'][:48]}")
        return 0
    if args.action == "show":
        t = board.get_task(args.task_id)
        if not t:
            print("task 없음")
            return 1
        print(json.dumps(t, indent=2, ensure_ascii=False))
        for c in board.list_comments(args.task_id):
            print(f"  - [{c['author']}] {c['body']}")
        return 0
    if args.action == "move":
        board.set_status(args.task_id, TaskStatus(args.status))
        print(f"{args.task_id} -> {args.status}")
        return 0
    if args.action == "comment":
        board.add_comment(args.task_id, args.author, args.body)
        print("ok")
        return 0
    return 1


def main(argv: List[str] | None = None) -> int:
    settings = load_settings()
    p = argparse.ArgumentParser(prog="sao", description="SuperAgent Orchestrator CLI")
    p.add_argument("--db", default=settings.db_path)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("board", help="Kanban 보드 조작")
    b.add_argument("action", choices=["list", "show", "move", "comment"])
    b.add_argument("task_id", nargs="?")
    b.add_argument("--status", default="todo")
    b.add_argument("--author", default="user")
    b.add_argument("--body", default="")
    b.set_defaults(func=cmd_board)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
