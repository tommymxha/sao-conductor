"""오프라인 데모용 모의 어댑터.

키가 없어도 전체 파이프라인(분해 -> 디스패치 -> Kanban -> 합성)을 재현한다.
프롬프트에 [refuse] / [fail] / [slow] 토큰을 넣으면 각각 거부/실패/지연이 재현된다.
"""
from __future__ import annotations

import asyncio
import hashlib
from typing import AsyncIterator

from ..models import AgentEvent, AgentEventType, AgentRequest
from .base import AgentError, BaseAdapter


class MockAdapter(BaseAdapter):
    kind = "mock"

    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]:
        prompt = req.prompt
        seed = int(hashlib.sha256((self.manifest.id + prompt).encode()).hexdigest()[:8], 16)
        delay = 0.35 if "[fast]" in prompt else 0.8
        if "[slow]" in prompt:
            delay = 2.2

        if "[refuse]" in prompt:
            await asyncio.sleep(delay)
            yield AgentEvent(
                type=AgentEventType.REFUSAL,
                text="요청하신 작업은 제 역할 범위 밖이라 수행할 수 없습니다.",
            )
            return

        if "[fail]" in prompt:
            await asyncio.sleep(delay)
            raise AgentError(f"{self.manifest.id}: 모의 실패")

        yield AgentEvent(
            type=AgentEventType.STEP,
            text=f"{self.manifest.name} 작업 시작 (task={req.task_id})",
        )
        steps = 3
        for i in range(steps):
            await asyncio.sleep(delay)
            yield AgentEvent(
                type=AgentEventType.DELTA,
                text=f"[{self.manifest.name}] 단계 {i + 1}/{steps} 결과 요약. ",
            )
        yield AgentEvent(
            type=AgentEventType.USAGE,
            data={"input_tokens": 800 + (seed % 400), "output_tokens": 200 + (seed % 200)},
        )
        yield AgentEvent(
            type=AgentEventType.DONE,
            text=f"{self.manifest.name} 완료: {req.title if hasattr(req, 'title') else req.task_id}",
        )
