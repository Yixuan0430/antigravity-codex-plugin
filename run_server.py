"""Zero-dependency local stdio MCP server for Antigravity <-> Official Codex.

Features:
- Pure local `codex app-server --stdio` bridge (zero reverse proxy, zero network libs).
- Streamlined 15-tool surface: 5 model-visible tools + 10 app-only UI tools.
- Native official Codex threads, full sandbox support (`read-only`, `workspace-write`,
  `danger-full-access`), live streaming, pinned threads, 5h/weekly quota & ghost-text reply.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 11):
    sys.stderr.write(
        f"Error: local-codex-bridge requires Python 3.11+ (current: {sys.version.split()[0]}). "
        "Install Python 3.11+ or set CODEX_BRIDGE_PYTHON.\n"
    )
    sys.exit(1)

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time
from typing import Any

from bridge import CodexBridgeClient, __version__
from bridge.client import DEFAULT_SYNC_WAIT_SEC, MAX_SAFE_WAIT_SEC, _resolve_sync_wait, _validate_wait


SERVER_INFO = {"name": "local-codex-bridge", "version": __version__}
SIDEBAR_URI = "ui://local-codex/sidebar.html"
DASHBOARD_URI = "ui://local-codex/dashboard.html"
MIME_MCP_APP = "text/html;profile=mcp-app"
UI_DIR = Path(__file__).resolve().parent / "ui"
MAX_STRUCTURED_BYTES = 512 * 1024
MAX_CONCURRENT_WAITS = 6
PROGRESS_INTERVAL_SEC = 1.0
SYNC_WAIT_SCHEMA = {"type": "number", "minimum": 0, "maximum": MAX_SAFE_WAIT_SEC, "default": DEFAULT_SYNC_WAIT_SEC}
EFFORT_ENUM = ["low", "medium", "high", "xhigh", "max", "ultra", "persistent"]
SANDBOX_ENUM = ["read-only", "workspace-write", "danger-full-access"]

RESOURCES: list[dict[str, Any]] = [
    {
        "uri": SIDEBAR_URI,
        "name": "Codex 实时状态",
        "description": "右侧边栏：原生 Codex 分屏对话工作台与实时任务进度。",
        "mimeType": MIME_MCP_APP,
        "_meta": {"ui": {"prefersBorder": False}},
    },
    {
        "uri": DASHBOARD_URI,
        "name": "Codex 控制台",
        "description": "全局全页工作台：原生历史会话、多轮流式对话、置顶与 5小时/周额度。",
        "mimeType": MIME_MCP_APP,
        "_meta": {"ui": {"prefersBorder": False}},
    },
]

TOOLS: list[dict[str, Any]] = [
    # ── Model-visible tools (strictly 5) ────────────────────────────────────
    {
        "name": "codex_ask",
        "description": "向本机官方 Codex 发起只读提问、方案评审或独立 Code Review（read-only 沙箱且允许联网，不修改本地文件；支持传 thread_id 续聊）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "thread_id": {"type": "string"},
                "cwd": {"type": "string"},
                "model": {"type": "string"},
                "reasoning_effort": {"type": "string", "enum": EFFORT_ENUM},
                "service_tier": {"type": "string", "description": "可选：服务速度档位（如 priority / fast / default）"},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 600},
                "sync_wait_sec": SYNC_WAIT_SCHEMA.copy(),
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
    },
    {
        "name": "codex_run_task",
        "description": "将开发/修改/终端任务派发给本机官方 Codex 执行（支持 read-only / workspace-write / danger-full-access，默认遵循 ~/.codex/config.toml 或回退至 workspace-write；cwd 可选，未填时自动创建隔离工作目录）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "cwd": {"type": "string"},
                "sandbox": {"type": "string", "enum": SANDBOX_ENUM},
                "thread_id": {"type": "string"},
                "model": {"type": "string"},
                "reasoning_effort": {"type": "string", "enum": EFFORT_ENUM},
                "service_tier": {"type": "string", "description": "可选：服务速度档位（如 priority / fast / default）"},
                "timeout_sec": {"type": "number", "minimum": 10, "maximum": 3600, "default": 900},
                "sync_wait_sec": SYNC_WAIT_SCHEMA.copy(),
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True},
    },
    {
        "name": "codex_task_status",
        "description": "查询、继续等待或取消已转入后台执行（handoff）的 Codex 任务（action: status / wait / cancel）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "minLength": 1},
                "action": {"type": "string", "enum": ["status", "wait", "cancel"], "default": "status"},
                "wait_sec": {"type": "number", "minimum": 5, "maximum": MAX_SAFE_WAIT_SEC, "default": 60},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
    },
    {
        "name": "codex_open_monitor",
        "description": "打开全局全页 Codex 工作台（原生历史会话、流式多轮对话、5小时/周额度与置顶管理）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        "_meta": {
            "ui": {"resourceUri": DASHBOARD_URI},
            "com.google.antigravity/ui": {"entrypoints": [{"type": "global", "title": "Codex"}]},
        },
    },
    {
        "name": "codex_open_status",
        "description": "打开右侧边栏 Codex 分屏工作台（支持直接多轮对话、附为当前对话上下文及实时状态）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
        "_meta": {
            "ui": {"resourceUri": SIDEBAR_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [{"type": "aux_pane", "title": "Codex", "hideFloatingComposer": True}]
            },
        },
    },
    # ── App-only tools (strictly 10, hidden from LLM) ───────────────────────
    {
        "name": "codex_app_discover_threads",
        "description": "App-only: list native local Codex threads along with defaults, pins, and active jobs.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}},
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_read_thread",
        "description": "App-only: load real message history, images, citations, steps, and real context usage from an existing Codex thread.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string", "minLength": 1},
                "max_turns": {"type": "integer", "minimum": 1, "maximum": 200, "default": 40},
                "before_turn": {"type": "integer", "minimum": 0, "description": "Optional exclusive turn index for loading earlier turns."},
            },
            "required": ["thread_id"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_chat_send",
        "description": "App-only: send a message to Codex on a native thread (or start a new one) and run an async turn.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "minLength": 1},
                "thread_id": {"type": "string"},
                "sandbox": {"type": "string", "enum": SANDBOX_ENUM},
                "cwd": {"type": "string"},
                "model": {"type": "string"},
                "reasoning_effort": {"type": "string"},
                "service_tier": {"type": "string"},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_chat_poll",
        "description": "App-only: poll live streaming text, thinking, steps, thread_id, and completion for a UI chat job.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string", "minLength": 1}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_chat_cancel",
        "description": "App-only: cancel a running UI chat job.",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string", "minLength": 1}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_models",
        "description": "App-only: list locally available official Codex models and user config defaults.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_quota",
        "description": "App-only: fetch official 5h/weekly quota via account/rateLimits/read.",
        "inputSchema": {
            "type": "object",
            "properties": {"refresh": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_pins",
        "description": "App-only: manage pinned native Codex threads (list / pin / unpin).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "pin", "unpin"]},
                "thread_id": {"type": "string"},
                "title": {"type": "string"},
                "cwd": {"type": "string"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_load_image",
        "description": "App-only: safely load a local image (path, file:// URI, or relative to cwd) as a size-bounded data URI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "minLength": 1},
                "cwd": {"type": "string"},
                "max_edge": {"type": "integer", "minimum": 160, "maximum": 2000, "default": 1400},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "codex_app_suggest_reply",
        "description": "App-only: predict a short ghost-text follow-up reply for the chat composer (native first, ephemeral lightweight fallback).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string"},
                "last_assistant_text": {"type": "string"},
                "last_user_text": {"type": "string"},
                "cwd": {"type": "string"},
                "force": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]

_STDOUT_LOCK = threading.Lock()


def _write_stdout(message: dict[str, Any]) -> None:
    payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
    with _STDOUT_LOCK:
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()


def _bound_structured(data: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if len(encoded) <= MAX_STRUCTURED_BYTES:
        return data
    bounded = dict(data)
    val = bounded.get("text")
    if isinstance(val, str) and len(val) > 8000:
        bounded["text"] = val[:8000] + "\n...[truncated]"
    return bounded


def _read_ui_resource(uri: str) -> str:
    uri_map = {SIDEBAR_URI: UI_DIR / "sidebar.html", DASHBOARD_URI: UI_DIR / "dashboard.html"}
    target = uri_map.get(uri)
    if target is None:
        raise LookupError(f"Unknown UI resource: {uri}")
    if not target.is_file():
        raise FileNotFoundError(f"UI file not found: {target}")
    return target.read_text(encoding="utf-8")


def _req_str(args: dict[str, Any], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"Parameter '{key}' must be a non-empty string.")
    return val


def _call_tool(
    client: CodexBridgeClient,
    name: str,
    args: dict[str, Any],
    *,
    received_at: float | None = None,
    can_wait: bool = True,
    progress_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    def wait_budget(requested: float) -> tuple[float, float | None]:
        if not can_wait:
            return 0.0, None
        deadline = received_at + min(requested, MAX_SAFE_WAIT_SEC) if received_at is not None else None
        return requested, deadline

    if name == "codex_ask":
        req = _validate_wait(args["sync_wait_sec"], "sync_wait_sec") if "sync_wait_sec" in args else _resolve_sync_wait(None)
        sw, dl = wait_budget(req)
        return client.ask(
            prompt=_req_str(args, "prompt"),
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            service_tier=args.get("service_tier"),
            thread_id=args.get("thread_id"),
            cwd=args.get("cwd"),
            timeout_sec=args.get("timeout_sec"),
            sync_wait_sec=sw,
            deadline=dl,
            progress_hook=progress_hook,
        )
    if name == "codex_run_task":
        req = _validate_wait(args["sync_wait_sec"], "sync_wait_sec") if "sync_wait_sec" in args else _resolve_sync_wait(None)
        sw, dl = wait_budget(req)
        return client.run_task(
            prompt=_req_str(args, "prompt"),
            cwd=args.get("cwd"),
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            service_tier=args.get("service_tier"),
            sandbox=args.get("sandbox"),
            thread_id=args.get("thread_id"),
            timeout_sec=args.get("timeout_sec"),
            sync_wait_sec=sw,
            deadline=dl,
            progress_hook=progress_hook,
        )
    if name == "codex_task_status":
        job_id = _req_str(args, "job_id")
        action = str(args.get("action") or "status").strip()
        if action not in {"status", "wait", "cancel"}:
            raise ValueError("Parameter 'action' must be one of: 'status', 'wait', 'cancel'.")
        if action == "cancel":
            return client.cancel_task(job_id)
        if action == "wait":
            req = _validate_wait(args["wait_sec"], "wait_sec") if "wait_sec" in args else 60.0
            if req < 5.0:
                raise ValueError(f"Parameter 'wait_sec' must be a number between 5 and {MAX_SAFE_WAIT_SEC:g}.")
            sw, dl = wait_budget(req)
            snap = client.task_status(job_id, wait_sec=sw, deadline=dl, progress_hook=progress_hook)
        else:
            snap = client.task_status(job_id, wait_sec=0.0)
        if snap.get("status") in {"running", "cancelling"}:
            snap["next_action"] = (
                f"Task is still running. Call codex_task_status(job_id='{job_id}', action='wait') "
                "to continue waiting, or action='cancel' to interrupt."
            )
        return snap
    if name in {"codex_open_monitor", "codex_open_status"}:
        return client.get_panel_state()
    if name == "codex_app_discover_threads":
        return client.discover_codex_threads(limit=int(args.get("limit", 20)))
    if name == "codex_app_read_thread":
        before = args.get("before_turn")
        return client.read_codex_thread(
            _req_str(args, "thread_id"),
            max_turns=int(args.get("max_turns", 40)),
            before_turn=int(before) if before is not None else None,
        )
    if name == "codex_app_chat_send":
        return client.app_chat_send(
            prompt=_req_str(args, "prompt"),
            thread_id=args.get("thread_id"),
            sandbox=args.get("sandbox"),
            cwd=args.get("cwd"),
            model=args.get("model"),
            reasoning_effort=args.get("reasoning_effort"),
            service_tier=args.get("service_tier"),
        )
    if name == "codex_app_chat_poll":
        return client.app_chat_poll(job_id=_req_str(args, "job_id"))
    if name == "codex_app_chat_cancel":
        return client.app_chat_cancel(job_id=_req_str(args, "job_id"))
    if name == "codex_app_models":
        return client.list_models()
    if name == "codex_app_quota":
        return client.get_quota(refresh=bool(args.get("refresh", args.get("force", False))))
    if name == "codex_app_pins":
        return client.manage_pins(
            action=_req_str(args, "action"),
            thread_id=args.get("thread_id"),
            title=args.get("title") or "",
            cwd=args.get("cwd") or "",
        )
    if name == "codex_app_load_image":
        return client.load_local_image(
            _req_str(args, "path"),
            cwd=args.get("cwd"),
            max_edge=int(args.get("max_edge", 1400)),
        )
    if name == "codex_app_suggest_reply":
        return client.suggest_reply(
            thread_id=args.get("thread_id"),
            last_assistant_text=args.get("last_assistant_text"),
            last_user_text=args.get("last_user_text"),
            cwd=args.get("cwd"),
            force=bool(args.get("force", False)),
        )
    raise LookupError(f"Unknown tool: {name}")


def handle_message(
    client: CodexBridgeClient,
    message: dict[str, Any],
    *,
    received_at: float | None = None,
    can_wait: bool = True,
    progress_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    method = message.get("method")
    params = message.get("params") or {}

    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-03-26"),
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": SERVER_INFO,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "resources/list":
        return {"resources": RESOURCES}
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise ValueError("Invalid resources/read uri.")
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": MIME_MCP_APP,
                    "text": _read_ui_resource(uri),
                    "_meta": {"ui": {"prefersBorder": False}},
                }
            ]
        }
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            raise ValueError("Invalid tools/call parameters.")
        try:
            data = _call_tool(client, name, args, received_at=received_at, can_wait=can_wait, progress_hook=progress_hook)
            if name == "codex_app_load_image":
                summary = {k: data.get(k) for k in ("ok", "name", "mime", "bytes", "original_bytes", "scaled", "error") if k in data}
                return {
                    "content": [{"type": "text", "text": json.dumps(summary, ensure_ascii=False)}],
                    "structuredContent": data,
                }
            if name == "codex_app_read_thread":
                summary = {
                    k: data.get(k)
                    for k in (
                        "thread_id",
                        "name",
                        "model",
                        "service_tier",
                        "total_turns",
                        "returned_turns",
                        "has_more",
                        "context_tokens",
                        "context_window",
                        "initial_suggestion_source",
                    )
                    if k in data
                }
                summary["has_initial_suggestion"] = bool(data.get("initial_suggestion"))
                return {
                    "content": [{"type": "text", "text": json.dumps(summary, ensure_ascii=False)}],
                    "structuredContent": data,
                }
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": _bound_structured(data),
            }
        except (RuntimeError, ValueError, FileNotFoundError) as exc:
            return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    raise LookupError(f"Unknown MCP method: {method}")


def _dispatch_request(
    client: CodexBridgeClient,
    message: dict[str, Any],
    *,
    received_at: float | None = None,
    can_wait: bool = True,
    wait_slot: threading.BoundedSemaphore | None = None,
) -> None:
    reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
    params = message.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    token = meta.get("progressToken") if isinstance(meta, dict) else None
    progress_lock = threading.Lock()
    stopped = False
    last_sent = float("-inf")
    progress = 0

    def notify(note: str) -> None:
        nonlocal last_sent, progress
        with progress_lock:
            now = time.monotonic()
            if stopped or now - last_sent < PROGRESS_INTERVAL_SEC:
                return
            last_sent = now
            progress += 1
            _write_stdout(
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/progress",
                    "params": {"progressToken": token, "progress": progress, "message": note},
                }
            )

    try:
        hook = notify if isinstance(token, (int, str)) and not isinstance(token, bool) else None
        reply["result"] = handle_message(client, message, received_at=received_at, can_wait=can_wait, progress_hook=hook)
    except LookupError as exc:
        reply["error"] = {"code": -32601, "message": str(exc)}
    except ValueError as exc:
        reply["error"] = {"code": -32602, "message": str(exc)}
    except Exception as exc:
        reply["error"] = {"code": -32603, "message": f"LocalCodexBridge internal error: {exc}"}
    finally:
        with progress_lock:
            stopped = True
        try:
            _write_stdout(reply)
        finally:
            if wait_slot is not None:
                wait_slot.release()


def main(argv: list[str] | None = None) -> int:
    client = CodexBridgeClient()
    if "--doctor" in (sys.argv[1:] if argv is None else argv):
        report = client.run_doctor()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    wait_slots = threading.BoundedSemaphore(MAX_CONCURRENT_WAITS)
    with (
        ThreadPoolExecutor(max_workers=4, thread_name_prefix="mcp-ctrl") as control_pool,
        ThreadPoolExecutor(max_workers=8, thread_name_prefix="mcp-wait") as wait_pool,
        ThreadPoolExecutor(max_workers=2, thread_name_prefix="mcp-suggest") as suggest_pool,
    ):
        for raw_line in sys.stdin.buffer:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                _write_stdout({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON."}})
                continue
            if not isinstance(message, dict) or "id" not in message:
                continue
            if message.get("method") == "tools/call":
                received_at = time.monotonic()
                params = message.get("params") or {}
                name = params.get("name")
                args = params.get("arguments") or {}
                if name == "codex_app_suggest_reply":
                    suggest_pool.submit(_dispatch_request, client, message, received_at=received_at, can_wait=False)
                    continue
                if name in {"codex_ask", "codex_run_task"}:
                    requested = args.get("sync_wait_sec", DEFAULT_SYNC_WAIT_SEC)
                elif name == "codex_task_status" and args.get("action") == "wait":
                    requested = args.get("wait_sec", 60.0)
                else:
                    requested = 0.0
                can_block = type(requested) in (int, float) and 0 < requested <= MAX_SAFE_WAIT_SEC
                if can_block and wait_slots.acquire(blocking=False):
                    try:
                        wait_pool.submit(_dispatch_request, client, message, received_at=received_at, wait_slot=wait_slots)
                    except Exception:
                        wait_slots.release()
                        raise
                else:
                    control_pool.submit(_dispatch_request, client, message, received_at=received_at, can_wait=False)
            else:
                _dispatch_request(client, message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
