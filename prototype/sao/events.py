"""인프로세스 이벤트 버스 -> SSE 스트림."""
from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Dict, List


class EventBus:
    """구독(sub) -> 발행(pub) 팬아웃. 구독자가 없으면 최근 이벤트만 버퍼에 보관."""

    def __init__(self, history: int = 500) -> None:
        self._subs: List[asyncio.Queue] = []
        self._history: List[Dict[str, Any]] = []
        self._history_limit = history
        self._seq = 0

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subs:
            self._subs.remove(q)

    def publish(self, event: Dict[str, Any]) -> None:
        self._seq += 1
        event = {**event, "seq": self._seq, "ts": event.get("ts") or _now()}
        self._history.append(event)
        if len(self._history) > self._history_limit:
            self._history = self._history[-self._history_limit:]
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                # 느린 소비자는 최신 이벤트만 유지
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except Exception:
                    pass

    def recent(self, since_seq: int = 0) -> List[Dict[str, Any]]:
        return [e for e in self._history if e.get("seq", 0) > since_seq]


def _now() -> float:
    import time

    return time.time()
