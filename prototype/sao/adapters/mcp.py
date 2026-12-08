"""MCP(Model Context Protocol) 어댑터.

stdio / streamable-http 전송을 지원하고 tools/list -> tools/call 로 에이전트를 호출한다.
MCP 서버 하나가 곧 "에이전트 하나"로 취급되어 등록된다.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, AsyncIterator, Dict

from ..models import AgentEvent, AgentEventType, AgentRequest
from .base import AgentError, BaseAdapter

PROTOCOL_VERSION = "2024-11-05"


class MCPAdapter(BaseAdapter):
    kind = "mcp"

    async def health(self) -> Dict[str, Any]:
        if self.manifest.mcp_transport == "stdio":
            if not self.manifest.command:
                return {"ok": False, "reason": "command 미설정"}
            return {"ok": True, "transport": "stdio"}
        return {"ok": bool(self.manifest.mcp_url), "transport": self.manifest.mcp_transport}

    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]:
        if self.manifest.mcp_transport != "stdio":
            raise AgentError(f"{self.manifest.id}: http 전송은 아직 미구현 (stdio만 지원)")
        if not self.manifest.command:
            raise AgentError(f"{self.manifest.id}: command 미설정")

        env = {**os.environ, **self.manifest.env}
        try:
            proc = await asyncio.create_subprocess_exec(
                self.manifest.command, *self.manifest.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                cwd=self.manifest.workdir,
                env=env,
            )
        except FileNotFoundError as exc:
            raise AgentError(f"{self.manifest.id}: 실행 파일 없음") from exc

        rpc = _RPC(proc)

        async def call(method: str, params: Dict[str, Any]) -> Dict[str, Any]:
            return await rpc.request(method, params)

        try:
            init = await call(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "sao-orchestrator", "version": "0.1.0"},
                },
            )
            await rpc.notify("notifications/initialized", {})
            tools = await call("tools/list", {})
            tool_names = [t.get("name") for t in (tools.get("result", {}).get("tools") or [])]
            yield AgentEvent(type=AgentEventType.STEP, text=f"mcp tools: {tool_names}")

            target = self.manifest.options.get("tool") or (tool_names[0] if tool_names else None)
            if not target:
                raise AgentError(f"{self.manifest.id}: 사용 가능한 MCP 도구가 없음")

            result = await call(
                "tools/call",
                {"name": target, "arguments": {"prompt": req.prompt, "task_id": req.task_id}},
            )
            content = result.get("result", {}).get("content") or []
            text = "".join(
                c.get("text", "") if isinstance(c, dict) else str(c) for c in content
            )
            if result.get("result", {}).get("isError"):
                yield AgentEvent(type=AgentEventType.ERROR, text=text)
            else:
                yield AgentEvent(type=AgentEventType.DELTA, text=text)
        finally:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        yield AgentEvent(type=AgentEventType.DONE)


class _RPC:
    def __init__(self, proc) -> None:
        self.proc = proc
        self._id = 0

    async def notify(self, method: str, params: Dict[str, Any]) -> None:
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        self.proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        await self.proc.stdin.drain()

    async def request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._id += 1
        rid = self._id
        payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        self.proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        await self.proc.stdin.drain()
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                raise AgentError("MCP 서버 연결 종료")
            try:
                msg = json.loads(line.decode("utf-8", "ignore"))
            except json.JSONDecodeError:
                continue
            if msg.get("id") == rid:
                return msg
