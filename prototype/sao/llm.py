"""OpenAI 호환 LLM 클라이언트 (플래너/합성/재서술 공용)."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import httpx

from .adapters.base import AgentError, AgentRateLimited


class LLMClient:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        json_mode: bool = False,
        temperature: float = 0.2,
        max_tokens: Optional[int] = 1024,
    ) -> str:
        payload: Dict[str, Any] = {"model": self.model, "messages": messages, "temperature": temperature}
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            r = await self._client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
        except httpx.HTTPError as exc:
            raise AgentError(f"LLM transport error: {exc}") from exc
        if r.status_code == 429:
            raise AgentRateLimited("LLM 429")
        if r.status_code >= 400:
            raise AgentError(f"LLM HTTP {r.status_code}: {r.text[:300]}")
        obj = r.json()
        choices = obj.get("choices") or []
        if not choices:
            return ""
        return (choices[0].get("message") or {}).get("content") or ""

    async def chat_json(self, messages: List[Dict[str, Any]], **kw) -> Dict[str, Any]:
        raw = await self.chat(messages, json_mode=True, **kw)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            start = raw.find("{")
            end = raw.rfind("}")
            if start >= 0 and end > start:
                return json.loads(raw[start:end + 1])
            raise
