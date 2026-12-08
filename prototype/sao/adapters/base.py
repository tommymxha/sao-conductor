"""어댑터 공통 계약.

전체 오케스트레이터는 오직 이 계약만 본다. 새 에이전트 = 새 어댑터 1개.
"""
from __future__ import annotations

from typing import Any, AsyncIterator, Dict, List, Optional

from ..models import AgentEvent, AgentEventType, AgentManifest, AgentRequest


class AgentError(RuntimeError):
    """어댑터 실행 오류."""


class AgentRateLimited(AgentError):
    """업스트림 429/쿼터 초과. 쿨다운 후 재라우팅 대상."""


class AgentRefused(AgentError):
    """에이전트가 작업 수행을 거부. 정책 엔진의 입력."""


class BaseAdapter:
    kind: str = "base"

    def __init__(self, manifest: AgentManifest) -> None:
        self.manifest = manifest

    # ------------------------------------------------------------------ API
    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]:
        raise NotImplementedError

    async def health(self) -> Dict[str, Any]:
        return {"ok": True, "kind": self.kind}

    # ------------------------------------------------------------- helpers
    def account(self, account_id: Optional[str] = None):
        if account_id:
            for acc in self.manifest.accounts:
                if acc.id == account_id:
                    return acc
        return self.manifest.accounts[0] if self.manifest.accounts else None

    def resolve_key(self, account_id: Optional[str] = None) -> Optional[str]:
        import os

        acc = self.account(account_id)
        if acc:
            if acc.api_key:
                return acc.api_key
            if acc.api_key_env:
                return os.environ.get(acc.api_key_env)
        if self.manifest.api_key:
            return self.manifest.api_key
        if self.manifest.api_key_env:
            return os.environ.get(self.manifest.api_key_env)
        return None

    def resolve_base_url(self, account_id: Optional[str] = None) -> Optional[str]:
        acc = self.account(account_id)
        if acc and acc.base_url:
            return acc.base_url
        return self.manifest.base_url

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens / 1000.0) * self.manifest.cost_in_per_1k + (
            output_tokens / 1000.0
        ) * self.manifest.cost_out_per_1k

    @staticmethod
    def delta(text: str) -> AgentEvent:
        return AgentEvent(type=AgentEventType.DELTA, text=text)
