"""네이티브 프로토콜 스캐폴드 (Muse).

참조: ldjx7/multi-agent-account-manager 의 src-tauri/src/protocol_muse.rs
 - GraphQL 게이트웨이: https://muse.ai
 - Noise WebSocket: wss://hatch.metaaivm.com/v1/noise
 - 핸드셰이크 패턴: Noise_XX_25519_AESGCM_SHA256
 - 메시지 프레임: Protobuf (varint + tag), 최대 청크 65489바이트
 - 서비스 ID: daemon=0, sentinel=1

이 어댑터는 "계약(contract)"만 확정해 둔 스캐폴드다. 실제 송수신은
Noise 키协商 + Protobuf 인코딩이 필요하며, 인증 쿠폰 없이는 동작할 수 없다.
전용 계정/자격 증명을 확보한 뒤 이 클래스만 채우면 즉시 프로덕션 级로 승격된다.
"""
from __future__ import annotations

from typing import Any, AsyncIterator, Dict

from ..models import AgentEvent, AgentEventType, AgentRequest
from .base import AgentError, BaseAdapter


class NativeMuseAdapter(BaseAdapter):
    kind = "native"

    MUSE_ORIGIN = "https://muse.ai"
    DEFAULT_NOISE_WS = "wss://hatch.metaaivm.com/v1/noise"
    NOISE_PATTERN = "Noise_XX_25519_AESGCM_SHA256"
    MAX_NOISE_CHUNK = 65489

    async def health(self) -> Dict[str, Any]:
        return {
            "ok": False,
            "reason": "native Muse 채널은 credential/protobuf 구현이 필요합니다 (스캐폴드).",
            "origin": self.MUSE_ORIGIN,
            "noise_ws": self.DEFAULT_NOISE_WS,
            "pattern": self.NOISE_PATTERN,
        }

    async def send(self, req: AgentRequest) -> AsyncIterator[AgentEvent]:
        raise AgentError(
            f"{self.manifest.id}: 네이티브 Muse 채널 미구현. "
            "openai_api 어댑터로 대체하거나 protocol_muse.rs 로직을 포팅하세요."
        )
        yield AgentEvent(type=AgentEventType.ERROR)
