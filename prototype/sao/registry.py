"""에이전트 레지스트리.

매니페스트(YAML/JSON)로 에이전트를 등록하면 코드를 건드리지 않고 즉시 붙는다.
절약(疊號) 저장소의 builtin_provider_specs() + custom-* 규칙을 계승.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

import yaml

from .adapters import FACTORIES, BaseAdapter
from .models import AgentId, AgentManifest, Capability


class AgentRegistry:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path
        self._agents: Dict[str, AgentManifest] = {}
        self._adapters: Dict[str, BaseAdapter] = {}
        self.reload()

    # ------------------------------------------------------------- loading
    def reload(self) -> int:
        if not self.path or not os.path.exists(self.path):
            return 0
        with open(self.path, "r", encoding="utf-8") as fh:
            if self.path.endswith(".json"):
                data = json.load(fh)
            else:
                data = yaml.safe_load(fh) or {}
        count = 0
        for item in data.get("agents", []) or []:
            try:
                manifest = AgentManifest(**item)
            except Exception:  # noqa: BLE001
                continue
            if AgentId.parse(manifest.id) is None:
                continue
            self.upsert(manifest)
            count += 1
        return count

    def upsert(self, manifest: AgentManifest) -> AgentManifest:
        self._agents[manifest.id] = manifest
        self._adapters[manifest.id] = FACTORIES[manifest.kind.value](manifest)
        return manifest

    def remove(self, agent_id: str) -> bool:
        if agent_id in self._agents:
            self._agents.pop(agent_id)
            self._adapters.pop(agent_id, None)
            return True
        return False

    # ------------------------------------------------------------- access
    def get(self, agent_id: str) -> Optional[AgentManifest]:
        return self._agents.get(agent_id)

    def adapter(self, agent_id: str) -> Optional[BaseAdapter]:
        return self._adapters.get(agent_id)

    def all(self) -> List[AgentManifest]:
        return list(self._agents.values())

    def enabled(self) -> List[AgentManifest]:
        return [a for a in self._agents.values() if a.enabled]

    def by_capability(self, cap: Capability) -> List[AgentManifest]:
        return [a for a in self.enabled() if cap in a.capabilities]

    def best_account(self, manifest: AgentManifest) -> Optional[str]:
        """쿼터가 가장 많이 남았고 쿨다운이 아닌 계정을 선택(절약 저장소 스마트切號)."""
        if not manifest.accounts:
            return None
        now = time.time()
        alive = [a for a in manifest.accounts if a.cooldown_until <= now]
        pool = alive or manifest.accounts
        pool.sort(
            key=lambda a: (
                a.quota_remaining if a.quota_remaining is not None else float("inf"),
                a.cooldown_until,
            )
        )
        return pool[0].id

    def describe(self) -> List[Dict[str, Any]]:
        out = []
        for m in self.enabled():
            out.append(
                {
                    "id": m.id,
                    "kind": m.kind.value,
                    "display": m.name,
                    "capabilities": [c.value for c in m.capabilities],
                    "self_hosted": m.self_hosted,
                    "rpm": m.rpm,
                    "tpm": m.tpm,
                    "policy": [p.value for p in m.policy],
                    "accounts": [
                        {
                            "id": a.id,
                            "label": a.label,
                            "quota_remaining": a.quota_remaining,
                            "quota_total": a.quota_total,
                            "cooldown_until": a.cooldown_until,
                        }
                        for a in m.accounts
                    ],
                    "model": m.model,
                    "base_url": m.base_url,
                    "command": m.command,
                }
            )
        return out
