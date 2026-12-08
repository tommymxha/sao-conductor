"""OpenAI 호환 API 어댑터.

base_url 하나만 바꾸면 OpenAI / Azure OpenAI / vLLM / Ollama(/v1) / Groq /
DeepSeek / Together / Gemini(OpenAI 호환) / 사내 게이트웨이가 모두 동일 코드로 붙는다.
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Dict

import httpx

from ..models import AgentEvent, AgentEventType, AgentRequest
from .base import AgentError, AgentRateLimited, BaseAdapter


class OpenAIAPIAdapter(BaseAdapter):
    kind = "openai_api"

    def __init__(self, manifest) -> None:
        super().__init__(manifest)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> Dict[str, Any]:
        base = (self.resolve_base_url() or "").rstrip("/")
        if not base:
            return {"ok": False, "reason": "base_url 미설정"}
        try:
            r = await self._client.get(f"{base}/models",
                                       headers=self._headers(), timeout=httpx.Timeout(10.0))
            return {"ok": r.status_code < 400, "status": r.status_code}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": str(exc)}

    def _headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        key = self.resolve_key()
        if key:
            h["Authorization"] = f"Bearer {key}"
        return h

    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]:
        base = (self.resolve_base_url(req.account_id) or "https://api.openai.com/v1").rstrip("/")
        model = self.manifest.model or "gpt-4o-mini"
        messages: list[Dict[str, Any]] = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        messages.append({"role": "user", "content": req.prompt})

        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": bool(self.manifest.options.get("stream", True)),
        }
        if req.tools:
            payload["tools"] = req.tools
        for k in ("temperature", "max_tokens", "top_p"):
            if k in self.manifest.options:
                payload[k] = self.manifest.options[k]

        try:
            async with self._client.stream(
                "POST", f"{base}/chat/completions", json=payload, headers=self._headers()
            ) as resp:
                if resp.status_code == 429:
                    raise AgentRateLimited(f"{self.manifest.id}: 429 rate limited")
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")[:400]
                    raise AgentError(f"{self.manifest.id}: HTTP {resp.status_code} {body}")
                if not payload["stream"]:
                    data = (await resp.aread()).decode("utf-8", "ignore")
                    obj = json.loads(data)
                    async for ev in self._handle_non_stream(obj):
                        yield ev
                    yield AgentEvent(type=AgentEventType.DONE)
                    return
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        obj = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    async for ev in self._handle_chunk(obj):
                        yield ev
        except httpx.HTTPError as exc:
            raise AgentError(f"{self.manifest.id}: transport error {exc}") from exc

        yield AgentEvent(type=AgentEventType.DONE)

    async def _handle_chunk(self, obj: Dict[str, Any]) -> AsyncIterator[AgentEvent]:
        choices = obj.get("choices") or []
        if choices:
            choice = choices[0]
            delta = choice.get("delta") or {}
            content = delta.get("content")
            if content:
                yield AgentEvent(type=AgentEventType.DELTA, text=content)
            refusal = delta.get("refusal")
            if refusal:
                yield AgentEvent(type=AgentEventType.REFUSAL, text=str(refusal))
            if choice.get("finish_reason") == "refusal":
                yield AgentEvent(type=AgentEventType.REFUSAL, text="finish_reason=refusal")
            if choice.get("finish_reason") == "content_filter":
                yield AgentEvent(type=AgentEventType.REFUSAL, text="finish_reason=content_filter")
            for tc in delta.get("tool_calls") or []:
                fn = tc.get("function") or {}
                args = fn.get("arguments") or ""
                try:
                    parsed = json.loads(args) if args else {}
                except json.JSONDecodeError:
                    parsed = {"_raw": args}
                yield AgentEvent(
                    type=AgentEventType.TOOL,
                    text=fn.get("name") or "",
                    data={"arguments": parsed, "call_id": tc.get("id")},
                )
        usage = obj.get("usage")
        if usage:
            yield AgentEvent(
                type=AgentEventType.USAGE,
                data={
                    "input_tokens": int(usage.get("prompt_tokens") or 0),
                    "output_tokens": int(usage.get("completion_tokens") or 0),
                    "cost": self.cost(
                        int(usage.get("prompt_tokens") or 0),
                        int(usage.get("completion_tokens") or 0),
                    ),
                },
            )

    async def _handle_non_stream(self, obj: Dict[str, Any]) -> AsyncIterator[AgentEvent]:
        choices = obj.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            content = msg.get("content")
            if content:
                yield AgentEvent(type=AgentEventType.DELTA, text=content)
            if msg.get("refusal"):
                yield AgentEvent(type=AgentEventType.REFUSAL, text=str(msg["refusal"]))
            if choices[0].get("finish_reason") in ("refusal", "content_filter"):
                yield AgentEvent(
                    type=AgentEventType.REFUSAL, text=f"finish_reason={choices[0].get('finish_reason')}"
                )
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                try:
                    parsed = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    parsed = {"_raw": fn.get("arguments")}
                yield AgentEvent(
                    type=AgentEventType.TOOL, text=fn.get("name") or "", data={"arguments": parsed}
                )
        usage = obj.get("usage")
        if usage:
            yield AgentEvent(
                type=AgentEventType.USAGE,
                data={
                    "input_tokens": int(usage.get("prompt_tokens") or 0),
                    "output_tokens": int(usage.get("completion_tokens") or 0),
                    "cost": self.cost(
                        int(usage.get("prompt_tokens") or 0),
                        int(usage.get("completion_tokens") or 0),
                    ),
                },
            )
