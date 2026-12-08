from .base import AgentError, AgentRateLimited, AgentRefused, BaseAdapter
from .cli import CLIAdapter
from .mcp import MCPAdapter
from .mock import MockAdapter
from .native_muse import NativeMuseAdapter
from .openai_api import OpenAIAPIAdapter

FACTORIES = {
    "openai_api": OpenAIAPIAdapter,
    "cli": CLIAdapter,
    "mcp": MCPAdapter,
    "mock": MockAdapter,
    "native": NativeMuseAdapter,
}

__all__ = [
    "AgentError", "AgentRateLimited", "AgentRefused", "BaseAdapter",
    "CLIAdapter", "MCPAdapter", "MockAdapter", "NativeMuseAdapter",
    "OpenAIAPIAdapter", "FACTORIES",
]
