"""Kanban 보드 저장소 (SQLite, WAL).

Hermes Agent의 kanban.db 개념을 차용:
  tasks / task_links / comments / events / runs / quotas
상태머신: triage | todo | ready | running | blocked | review | done | archived
진행상황(progress)은 태스크 행에 함께 저장해 대시보드/CLI/SSE가 동일 값을 본다.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Dict, Iterable, List, Optional

from .models import EventType, TaskStatus, new_id, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    board TEXT NOT NULL DEFAULT 'default',
    run_id TEXT,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    agent_id TEXT,
    progress REAL NOT NULL DEFAULT 0,
    progress_note TEXT NOT NULL DEFAULT '',
    eta_seconds REAL,
    priority INTEGER NOT NULL DEFAULT 50,
    mode TEXT,
    parents TEXT NOT NULL DEFAULT '[]',
    children TEXT NOT NULL DEFAULT '[]',
    idempotency_key TEXT UNIQUE,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    budget_tokens INTEGER NOT NULL DEFAULT 0,
    used_tokens INTEGER NOT NULL DEFAULT 0,
    steps_done INTEGER NOT NULL DEFAULT 0,
    steps_total INTEGER NOT NULL DEFAULT 0,
    deadline_s REAL NOT NULL DEFAULT 180,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    heartbeat_at REAL,
    result TEXT,
    error TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    policy TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_run ON tasks(run_id);
CREATE INDEX IF NOT EXISTS idx_tasks_agent ON tasks(agent_id);

CREATE TABLE IF NOT EXISTS task_links (
    parent TEXT NOT NULL,
    child TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (parent, child)
);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    author TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_comments_task ON comments(task_id);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT,
    run_id TEXT,
    type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    goal TEXT NOT NULL,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    board TEXT NOT NULL DEFAULT 'default',
    created_at REAL NOT NULL,
    finished_at REAL,
    metadata TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS quotas (
    agent_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL DEFAULT '',
    remaining REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    cooldown_until REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
"""


class Board:
    def __init__(self, path: str = "./sao_board.db") -> None:
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.executescript(SCHEMA)

    # ------------------------------------------------------------ helpers
    def _exec(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------ runs
    def create_run(self, goal: str, mode: str, board: str = "default",
                   metadata: Optional[Dict[str, Any]] = None) -> str:
        run_id = new_id("r")
        self._exec(
            "INSERT INTO runs (id, goal, status, mode, board, created_at, metadata)"
            " VALUES (?,?,?,?,?,?,?)",
            (run_id, goal, "running", mode, board, now(), json.dumps(metadata or {}, ensure_ascii=False)),
        )
        return run_id

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        if "metadata" in fields and not isinstance(fields["metadata"], str):
            fields["metadata"] = json.dumps(fields["metadata"], ensure_ascii=False)
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), run_id))

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        row = self._exec("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return _row_to_dict(row) if row else None

    def list_runs(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self._exec("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [_row_to_dict(r) for r in rows]

    # ------------------------------------------------------------ tasks
    def create_task(self, **kw: Any) -> str:
        task_id = kw.pop("id", None) or new_id("t")
        kw["id"] = task_id
        ts = now()
        kw.setdefault("board", "default")
        kw.setdefault("title", "")
        kw.setdefault("body", "")
        kw.setdefault("status", TaskStatus.TRIAGE.value)
        kw.setdefault("agent_id", None)
        kw.setdefault("mode", None)
        kw.setdefault("parents", [])
        kw.setdefault("policy", None)
        kw.setdefault("deadline_s", 180)
        kw.setdefault("max_attempts", 3)
        parents = kw.pop("parents") or []
        children = kw.pop("children", []) or []
        kw["parents"] = json.dumps(parents)
        kw["children"] = json.dumps(children)
        kw["metadata"] = json.dumps(kw.pop("metadata", {}) or {}, ensure_ascii=False)
        kw["created_at"] = ts
        kw["updated_at"] = ts
        cols = ", ".join(kw.keys())
        marks = ", ".join(["?"] * len(kw))
        self._exec(f"INSERT INTO tasks ({cols}) VALUES ({marks})", tuple(kw.values()))
        for p in parents:
            self.link(p, task_id)
        return task_id

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        row = self._exec("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            return None
        return _row_to_dict(row)

    def list_tasks(self, board: str = "default", run_id: Optional[str] = None,
                   status: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM tasks WHERE board=?"
        params: List[Any] = [board]
        if run_id:
            sql += " AND run_id=?"
            params.append(run_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY priority DESC, created_at ASC"
        rows = self._exec(sql, params).fetchall()
        return [_row_to_dict(r) for r in rows]

    def update_task(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        if "metadata" in fields and not isinstance(fields["metadata"], str):
            fields["metadata"] = json.dumps(fields["metadata"], ensure_ascii=False)
        if "parents" in fields and not isinstance(fields["parents"], str):
            fields["parents"] = json.dumps(fields["parents"])
        if "children" in fields and not isinstance(fields["children"], str):
            fields["children"] = json.dumps(fields["children"])
        fields["updated_at"] = now()
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), task_id))

    def set_status(self, task_id: str, status: TaskStatus, **fields: Any) -> None:
        fields["status"] = status.value
        if status is TaskStatus.RUNNING:
            fields.setdefault("started_at", now())
        if status.is_terminal:
            fields.setdefault("finished_at", now())
        self.update_task(task_id, **fields)

    def claim(self, task_id: str, run_id: str) -> bool:
        """원자적 claim: ready -> running. 이미 다른 워커가 잡았으면 False."""
        ts = now()
        cur = self._exec(
            "UPDATE tasks SET status=?, run_id=?, started_at=?, heartbeat_at=?,"
            " attempts=attempts+1, updated_at=? WHERE id=? AND status=?",
            (TaskStatus.RUNNING.value, run_id, ts, ts, ts, task_id, TaskStatus.READY.value),
        )
        return cur.rowcount == 1

    def heartbeat(self, task_id: str, note: str = "") -> None:
        self.update_task(task_id, heartbeat_at=now(), progress_note=note or
                         self._progress_note(task_id))

    def _progress_note(self, task_id: str) -> str:
        row = self._exec("SELECT progress_note FROM tasks WHERE id=?", (task_id,)).fetchone()
        return row["progress_note"] if row else ""

    # ------------------------------------------------------------ links
    def link(self, parent: str, child: str) -> None:
        self._exec("INSERT OR IGNORE INTO task_links (parent, child, created_at) VALUES (?,?,?)",
                   (parent, child, now()))
        # 행별 상관 서브쿼리(자기참조 링크 방지)
        self._exec(
            "UPDATE tasks SET"
            " parents=(SELECT json_group_array(parent) FROM task_links WHERE child=tasks.id),"
            " children=(SELECT json_group_array(child) FROM task_links WHERE parent=tasks.id)"
            " WHERE id IN (?,?)",
            (child, parent),
        )

    def links(self, task_id: str) -> Dict[str, List[str]]:
        parents = [r["parent"] for r in self._exec(
            "SELECT parent FROM task_links WHERE child=?", (task_id,)).fetchall()]
        children = [r["child"] for r in self._exec(
            "SELECT child FROM task_links WHERE parent=?", (task_id,)).fetchall()]
        return {"parents": parents, "children": children}

    def promote_ready(self) -> List[str]:
        """todo -> ready: 모든 부모가 done 인 태스크를 승격."""
        promoted: List[str] = []
        for t in self.list_tasks():
            if t["status"] != TaskStatus.TODO.value:
                continue
            parents = t["parents"] if isinstance(t["parents"], list) else json.loads(t["parents"] or "[]")
            if not parents:
                continue
            states = []
            for p in parents:
                row = self._exec("SELECT status FROM tasks WHERE id=?", (p,)).fetchone()
                states.append(row["status"] if row else "missing")
            if all(s == TaskStatus.DONE.value for s in states):
                self.set_status(t["id"], TaskStatus.READY)
                promoted.append(t["id"])
        return promoted

    # ------------------------------------------------------------ comments / events
    def add_comment(self, task_id: str, author: str, body: str) -> int:
        cur = self._exec(
            "INSERT INTO comments (task_id, author, body, created_at) VALUES (?,?,?,?)",
            (task_id, author, body, now()),
        )
        return int(cur.lastrowid or 0)

    def list_comments(self, task_id: str) -> List[Dict[str, Any]]:
        rows = self._exec("SELECT * FROM comments WHERE task_id=? ORDER BY id ASC", (task_id,)).fetchall()
        return [_row_to_dict(r) for r in rows]

    def add_event(self, type_: str, task_id: Optional[str] = None,
                  run_id: Optional[str] = None, payload: Optional[Dict[str, Any]] = None) -> int:
        cur = self._exec(
            "INSERT INTO events (task_id, run_id, type, payload, created_at) VALUES (?,?,?,?,?)",
            (task_id, run_id, type_, json.dumps(payload or {}, ensure_ascii=False), now()),
        )
        return int(cur.lastrowid or 0)

    def list_events(self, task_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        if task_id:
            rows = self._exec(
                "SELECT * FROM events WHERE task_id=? ORDER BY id DESC LIMIT ?", (task_id, limit)).fetchall()
        else:
            rows = self._exec("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [_row_to_dict(r) for r in rows]

    # ------------------------------------------------------------ quotas
    def set_quota(self, agent_id: str, remaining: float, total: float = 0.0,
                  account_id: str = "", cooldown_until: float = 0.0) -> None:
        self._exec(
            "INSERT INTO quotas (agent_id, account_id, remaining, total, cooldown_until, updated_at)"
            " VALUES (?,?,?,?,?,?) ON CONFLICT(agent_id) DO UPDATE SET"
            " account_id=excluded.account_id, remaining=excluded.remaining, total=excluded.total,"
            " cooldown_until=excluded.cooldown_until, updated_at=excluded.updated_at",
            (agent_id, account_id, remaining, total, cooldown_until, now()),
        )

    def get_quota(self, agent_id: str) -> Optional[Dict[str, Any]]:
        row = self._exec("SELECT * FROM quotas WHERE agent_id=?", (agent_id,)).fetchone()
        return _row_to_dict(row) if row else None

    def list_quotas(self) -> List[Dict[str, Any]]:
        rows = self._exec("SELECT * FROM quotas ORDER BY agent_id").fetchall()
        return [_row_to_dict(r) for r in rows]

    # ------------------------------------------------------------ snapshot
    def snapshot(self, board: str = "default") -> Dict[str, Any]:
        tasks = self.list_tasks(board)
        return {
            "tasks": tasks,
            "runs": self.list_runs(),
            "quotas": self.list_quotas(),
            "generated_at": now(),
        }


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for key in ("parents", "children"):
        if key in d and isinstance(d[key], str):
            try:
                d[key] = json.loads(d[key] or "[]")
            except Exception:
                d[key] = []
    if "metadata" in d and isinstance(d["metadata"], str):
        try:
            d["metadata"] = json.loads(d["metadata"] or "{}")
        except Exception:
            d["metadata"] = {}
    return d
