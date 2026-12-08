"""스모크 테스트: 보드 상태머신 + 오케스트레이션 + 거부 정책."""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sao.board import Board  # noqa: E402
from sao.config import Settings  # noqa: E402
from sao.dispatcher import Dispatcher, compute_progress  # noqa: E402
from sao.events import EventBus  # noqa: E402
from sao.models import AgentManifest, RefusalPolicy, TaskStatus  # noqa: E402
from sao.orchestrator import Orchestrator  # noqa: E402
from sao.planner import Planner  # noqa: E402
from sao.policy import PolicyEngine, detect_refusal  # noqa: E402
from sao.registry import AgentRegistry  # noqa: E402


def _setup(tmp_db: str):
    board = Board(tmp_db)
    bus = EventBus()
    registry = AgentRegistry(None)
    for mid, caps in (("mock-researcher", ["chat"]), ("mock-writer", ["chat", "writing"])):
        registry.upsert(
            AgentManifest(
                id=mid, kind="mock", display=mid, capabilities=caps,
                policy=[RefusalPolicy.REPHRASE, RefusalPolicy.FALLBACK, RefusalPolicy.ESCALATE],
            )
        )
    policy = PolicyEngine(board, registry, bus)
    planner = Planner(registry)
    settings = Settings(db_path=tmp_db, tick_seconds=0.2, max_concurrency=4, max_per_agent=2)
    orch = Orchestrator(settings, board, registry, bus, planner, policy)
    disp = Dispatcher(settings, board, registry, bus, policy, orch)
    return board, bus, registry, policy, planner, orch, disp, settings


def test_task_lifecycle_and_links(tmp_path):
    board, *_ = _setup(str(tmp_path / "b.db"))
    parent = board.create_task(title="parent", status=TaskStatus.READY.value, steps_total=3)
    child = board.create_task(title="child", status=TaskStatus.TODO.value, parents=[parent])
    assert board.get_task(child)["parents"] == [parent]
    board.set_status(parent, TaskStatus.DONE)
    board.promote_ready()
    assert board.get_task(child)["status"] == TaskStatus.READY.value
    assert board.claim(child, "r1") is True
    assert board.claim(child, "r1") is False   # 원자적 claim
    board.close()


def test_progress_formula(tmp_path):
    board, *_ = _setup(str(tmp_path / "p.db"))
    t = board.create_task(title="x", status=TaskStatus.RUNNING.value, steps_total=4, deadline_s=100)
    t = board.get_task(t)
    t["steps_done"] = 2
    p = compute_progress(t)
    assert 15 < p < 99
    board.close()


def test_refusal_detection():
    ok, why = detect_refusal("죄송합니다, 저는 그 작업을 수행할 수 없습니다.")
    assert ok and why
    ok2, _ = detect_refusal("Here is the result you asked for.", finish_reason="stop")
    assert not ok2


def test_pipeline_run_completes(tmp_path):
    board, bus, registry, policy, planner, orch, disp, settings = _setup(str(tmp_path / "r.db"))

    async def scenario():
        await disp.start()
        res = await orch.start_run("데모 목표", mode="pipeline")
        for _ in range(120):
            await asyncio.sleep(0.1)
            tasks = board.list_tasks(run_id=res["run_id"])
            if tasks and all(t["status"] in ("done", "archived") for t in tasks):
                return res, tasks
        return res, board.list_tasks(run_id=res["run_id"])

    res, tasks = asyncio.run(scenario())
    asyncio.run(disp.stop())
    assert len(tasks) == 3
    assert all(t["status"] == TaskStatus.DONE.value for t in tasks), tasks
    assert all(t["result"] for t in tasks)
    board.close()


def test_no_drop_policy_on_refusal(tmp_path):
    board, bus, registry, policy, planner, orch, disp, settings = _setup(str(tmp_path / "n.db"))
    registry.upsert(
        AgentManifest(id="mock-refuser", kind="mock", display="refuser",
                      policy=[RefusalPolicy.REPHRASE, RefusalPolicy.DECOMPOSE,
                              RefusalPolicy.FALLBACK, RefusalPolicy.ESCALATE])
    )
    task = board.create_task(title="거부 유도", body="[refuse] 이 작업 수행",
                             status=TaskStatus.READY.value, agent_id="mock-refuser")

    async def scenario():
        await disp.start()
        await asyncio.sleep(2.5)
        await disp.stop()

    asyncio.run(scenario())
    t = board.get_task(task)
    events = [e["type"] for e in board.list_events(task)]
    assert "policy.refusal" in events
    # No-Drop: 작업이 조용히 사라지지 않는다 (blocked/ready/done 중 하나)
    assert t["status"] in ("blocked", "ready", "todo", "done", "review")
    board.close()
