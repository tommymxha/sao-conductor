"""로컬 CLI 에이전트 어댑터.

claude -p / codex exec / gemini -p / opencode / pi 등
"프롬프트를 stdin 으로 넘기고 stdout 을 스트림"하는 방식을 표준화.
JSONL 출력이면 이벤트로 파싱, 아니면 텍스트 델타로 취급.
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, AsyncIterator, Dict

from ..models import AgentEvent, AgentEventType, AgentRequest
from .base import AgentError, BaseAdapter


class CLIAdapter(BaseAdapter):
    kind = "cli"

    async def health(self) -> Dict[str, Any]:
        if not self.manifest.command:
            return {"ok": False, "reason": "command 미설정"}
        try:
            proc = await asyncio.create_subprocess_exec(
                self.manifest.command, "--version",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
            return {"ok": proc.returncode == 0, "version": out.decode("utf-8", "ignore").strip()[:80]}
        except FileNotFoundError:
            return {"ok": False, "reason": f"명령을 찾을 수 없음: {self.manifest.command}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": str(exc)}

    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]:
        if not self.manifest.command:
            raise AgentError(f"{self.manifest.id}: command 미설정")

        env = {**os.environ, **self.manifest.env}
        prompt = req.prompt if not req.system else f"{req.system}\n\n{req.prompt}"
        try:
            proc = await asyncio.create_subprocess_exec(
                self.manifest.command, *self.manifest.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.manifest.workdir,
                env=env,
            )
        except FileNotFoundError as exc:
            raise AgentError(f"{self.manifest.id}: 실행 파일 없음 ({self.manifest.command})") from exc

        try:
            proc.stdin.write(prompt.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass

        async for raw in proc.stdout:
            line = raw.decode("utf-8", "ignore").strip()
            if not line:
                continue
            event = self._parse_line(line)
            if event is not None:
                yield event

        stderr = b""
        try:
            stderr = await asyncio.wait_for(proc.stderr.read(), timeout=5)
        except Exception:  # noqa: BLE001
            pass
        rc = await proc.wait()
        if rc != 0:
            raise AgentError(
                f"{self.manifest.id}: exit {rc} {stderr.decode('utf-8', 'ignore')[-300:]}"
            )
        yield AgentEvent(type=AgentEventType.DONE)

    def _parse_line(self, line: str):
        if not line.startswith("{"):
            return AgentEvent(type=AgentEventType.DELTA, text=line)
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return AgentEvent(type=AgentEventType.DELTA, text=line)
        if not isinstance(obj, dict):
            return AgentEvent(type=AgentEventType.DELTA, text=line)
        etype = obj.get("type") or obj.get("event") or ""
        text = obj.get("text") or obj.get("content") or obj.get("message") or ""
        if etype in ("refusal", "blocked"):
            return AgentEvent(type=AgentEventType.REFUSAL, text=str(text or etype))
        if etype in ("tool_use", "tool_call", "tool"):
            return AgentEvent(
                type=AgentEventType.TOOL,
                text=str(obj.get("name") or obj.get("tool") or ""),
                data={"arguments": obj.get("input") or obj.get("arguments") or {}},
            )
        if etype in ("error", "failure"):
            return AgentEvent(type=AgentEventType.ERROR, text=str(text))
        if isinstance(text, list):
            text = "".join(
                p.get("text", "") if isinstance(p, dict) else str(p) for p in text
            )
        return AgentEvent(type=AgentEventType.DELTA, text=str(text))
