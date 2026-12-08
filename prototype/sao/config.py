"""환경변수 기반 설정."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    db_path: str = field(default_factory=lambda: os.environ.get("SAO_DB", "./sao_board.db"))
    manifest_path: str = field(default_factory=lambda: os.environ.get("SAO_MANIFEST", "./agents.yaml"))
    host: str = field(default_factory=lambda: os.environ.get("SAO_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _i("SAO_PORT", 8848))
    web_dir: str = field(default_factory=lambda: os.environ.get("SAO_WEB_DIR", "./web"))
    board: str = field(default_factory=lambda: os.environ.get("SAO_BOARD", "default"))

    # 디스패처
    tick_seconds: float = field(default_factory=lambda: _f("SAO_TICK", 2.0))
    max_concurrency: int = field(default_factory=lambda: _i("SAO_MAX_CONCURRENCY", 8))
    max_per_agent: int = field(default_factory=lambda: _i("SAO_MAX_PER_AGENT", 3))
    claim_ttl: float = field(default_factory=lambda: _f("SAO_CLAIM_TTL", 90.0))
    failure_limit: int = field(default_factory=lambda: _i("SAO_FAILURE_LIMIT", 2))
    max_attempts: int = field(default_factory=lambda: _i("SAO_MAX_ATTEMPTS", 3))

    # 플래너용 LLM (OpenAI 호환)
    llm_base_url: str = field(default_factory=lambda: os.environ.get("SAO_LLM_BASE_URL", ""))
    llm_model: str = field(default_factory=lambda: os.environ.get("SAO_LLM_MODEL", "gpt-4o-mini"))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("SAO_LLM_API_KEY", ""))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)


def load_settings() -> Settings:
    return Settings()
