"""Local zero-dependency Antigravity <-> Official OpenAI Codex MCP Bridge."""

from bridge.__version__ import __version__
from bridge.client import CodexBridgeClient
from bridge.discovery import find_codex_exe, read_codex_defaults
from bridge.sessions import PinStore

__all__ = [
    "CodexBridgeClient",
    "PinStore",
    "__version__",
    "find_codex_exe",
    "read_codex_defaults",
]
