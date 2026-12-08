"""도메인 모델.

절약(疊號) 저장소의 ProviderId 패턴을 계승: ProviderId -> AgentId,
ProviderSpec -> AgentManifest, builtin_provider_specs() -> builtin manifests.
"""
from __future__ import annotations

import re
import time
import uuid
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


def now() -> float:
    return time.time()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------- enums
class TaskStatus(str, Enum):
    TRIAGE = "triage"
    TODO = "todo"
    READY = "ready"
    RUNNING = "running"
    BLOCKED = "blocked"
    REVIEW = "review"
    DONE = "done"
    ARCHIVED = "archived"

    @property
    def is_terminal(self) -> bool:
        return self in (TaskStatus.DONE, TaskStatus.ARCHIVED)


class AgentKind(str, Enum):
    OPENAI_API = "openai_api"
    CLI = "cli"
    MCP = "mcp"
    NATIVE = "native"
    MOCK = "mock"


class Capability(str, Enum):
    CHAT = "chat"
    REASONING = "reasoning"
    CODE = "code"
    WRITING = "writing"
    RESEARCH = "research"
    VISION = "vision"
    TOOLS = "tools"
    LONGCTX = "longctx"


class RefusalPolicy(str, Enum):
    """거부(리퍼럴)시 수행 정책. 사용자 선택 가능."""

    STRICT = "strict"          # 거부 그대로 실패 -> blocked 보고
    REPHRASE = "rephrase"      # 안전한 재서술 후 동일 에이전트 재시도
    DECOMPOSE = "decompose"    # 하위 태스크로 쪼개어 다른 에이전트로 라우팅
    FALLBACK = "fallback"      # 동일 capability의 대체 에이전트로 라우팅
    ESCALATE = "escalate"      # 사람에게 에스컬레이션(수동 개입)
    PERMISSIVE = "permissive"  # 사용자 소유(self_hosted) 모델 전용 실행우선 프롬프트


class EventType(str, Enum):
    TASK_CREATED = "task.created"
    TASK_STATUS = "task.status"
    TASK_PROGRESS = "task.progress"
    TASK_COMPLETED = "task.completed"
    TASK_FAILED = "task.failed"
    TASK_BLOCKED = "task.blocked"
    TASK_COMMENT = "task.comment"
    RUN_CREATED = "run.created"
    RUN_STATUS = "run.status"
    RUN_PROGRESS = "run.progress"
    AGENT_EVENT = "agent.event"
    REFUSAL = "policy.refusal"
    POLICY_ACTION = "policy.action"
    QUOTA = "quota.update"
    LOG = "log"


class AgentEventType(str, Enum):
    DELTA = "delta"
    TOOL = "tool"
    STEP = "step"
    REFUSAL = "refusal"
    USAGE = "usage"
    ERROR = "error"
    DONE = "done"


# ---------------------------------------------------------------- ids
class AgentId(str):
    """절약(疊號)의 ProviderId와 동일 규칙: 소문자/숫자/-/_ , 2~40자, custom- 접두사 허용."""

    RE = re.compile(r"^[a-z0-9_-]{2,40}$")

    @classmethod
    def parse(cls, value: str) -> Optional["AgentId"]:
        clean = value.strip().lower()
        if not cls.RE.match(clean):
            return None
        return cls(clean)


# ---------------------------------------------------------------- wire models
class AccountConfig(BaseModel):
    """동일 제공자의 복수 자격증명 풀(절약 저장소의 멀티계정 계층)."""

    id: str
    label: str = ""
    api_key_env: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    quota_remaining: Optional[float] = None
    quota_total: Optional[float] = None
    cooldown_until: float = 0.0


class AgentManifest(BaseModel):
    id: str
    kind: AgentKind
    display: str = ""
    enabled: bool = True

    # openai_api / mcp(http)
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key_env: Optional[str] = None
    api_key: Optional[str] = None

    # cli
    command: Optional[str] = None
    args: List[str] = Field(default_factory=list)
    env: Dict[str, str] = Field(default_factory=dict)
    workdir: Optional[str] = None

    # mcp(stdio)
    mcp_transport: str = "stdio"   # stdio | http
    mcp_url: Optional[str] = None

    capabilities: List[Capability] = Field(default_factory=lambda: [Capability.CHAT])
    self_hosted: bool = False       # 사용자 소유(로컬) 모델 여부

    # 비용/한도
    rpm: int = 60
    tpm: int = 120_000
    cost_in_per_1k: float = 0.0
    cost_out_per_1k: float = 0.0

    # 거부 정책 체인 (사용자가 에이전트별로 선택)
    policy: List[RefusalPolicy] = Field(
        default_factory=lambda: [
            RefusalPolicy.REPHRASE,
            RefusalPolicy.DECOMPOSE,
            RefusalPolicy.FALLBACK,
            RefusalPolicy.ESCALATE,
        ]
    )

    accounts: List[AccountConfig] = Field(default_factory=list)
    options: Dict[str, Any] = Field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.display or self.id


class AgentRequest(BaseModel):
    task_id: str
    prompt: str
    system: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)
    deadline_s: float = 180.0
    max_steps: int = 12
    tools: List[str] = Field(default_factory=list)
    account_id: Optional[str] = None


class AgentEvent(BaseModel):
    type: AgentEventType
    text: str = ""
    data: Dict[str, Any] = Field(default_factory=dict)


class AgentUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
