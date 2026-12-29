"""Persistent local client for official `codex app-server --stdio`.

Security guarantees:
- Communicates strictly via local stdin/stdout pipes with the official Codex binary.
- Zero HTTP/socket/network libraries imported or called.
- Strips OPENAI_API_KEY / CODEX_API_KEY by default so official ChatGPT login is used.
- Keeps local state minimal (only `data/pins.json` and `data/quota_cache.json`).
"""

from __future__ import annotations

import atexit
import base64
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
import uuid

from bridge.__version__ import __version__
from bridge.discovery import find_codex_exe, read_codex_defaults, resolve_model_context_window
from bridge.sessions import PinStore


VALID_SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
DEFAULT_SANDBOX_FALLBACK = "workspace-write"
_FONT_SCALE_MIN = 0.75
_FONT_SCALE_MAX = 1.5
_WIN_FILE_URI_DRIVE_RE = re.compile(r"^/[A-Za-z]:/")

_ITEM_LABELS = {
    "commandExecution": "执行命令",
    "fileChange": "修改文件",
    "reasoning": "思考推理",
    "agentMessage": "回复消息",
    "mcpToolCall": "MCP 工具调用",
    "dynamicToolCall": "动态工具调用",
    "collabAgentToolCall": "子代理协作",
    "subAgentActivity": "子代理活动",
    "webSearch": "网页搜索",
    "imageView": "查看图片",
    "imageGeneration": "生成图片",
    "contextCompaction": "上下文压缩",
    "plan": "制定计划",
}

_IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}
_IMAGE_SCALE_THRESHOLD_BYTES = 300 * 1024
_IMAGE_MAX_RAW_BYTES = 550 * 1024
_IMAGE_MAX_INPUT_BYTES = 50 * 1024 * 1024
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\r\n]+)\)")
_PCT_HEX_RE = re.compile(rb"%([0-9a-fA-F]{2})")
_REMOTE_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_MAX_THREAD_PAYLOAD_BYTES = 850 * 1024
_AUTOMATION_INSTR_RE = re.compile(r"<instructions>([\s\S]*?)</instructions>", re.IGNORECASE)
_AUTOMATION_TIME_RE = re.compile(r"<current_time_iso>\s*([^<\s]+)\s*</current_time_iso>", re.IGNORECASE)
_AUTOMATION_META_RE = re.compile(
    r"<(?:automation_id|current_time_iso)>[\s\S]*?</(?:automation_id|current_time_iso)>",
    re.IGNORECASE,
)
_HEARTBEAT_TAG_RE = re.compile(r"</?heartbeat\b[^>]*>", re.IGNORECASE)

_SUGGEST_CACHE_MAX = 128
_SUGGEST_CACHE_TTL_SEC = 1800.0
_SUGGEST_DEFAULT_TIMEOUT_SEC = 12.0
_SUGGEST_MAX_CJK_CHARS = 55
_SUGGEST_MAX_LATIN_CHARS = 110
_SUGGEST_FAST_MODEL_KEYWORDS = ("mini", "nano", "flash", "fast", "lite", "spark")
_SUGGEST_HIDDEN_MODELS = {"codex-auto-review", "gpt-reserve"}
_SUGGEST_PREFIX_RE = re.compile(
    r"^(?:(?:user|assistant|next|suggestion|reply|follow[- ]?up|用户|建议|回复|追问|下一句)\s*[:：]\s*|[-•*]\s+|\d+[.)、]\s+)+",
    re.IGNORECASE,
)
_SUGGEST_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_SUGGEST_REFUSAL_RE = re.compile(r"^(?:n/?a|none|null|无建议|暂无建议|没有建议)$", re.IGNORECASE)
_SUGGEST_BASE_INSTRUCTIONS = (
    "You predict the single most likely short follow-up message the user will type next in this conversation. "
    "Output ONLY the raw message text as a single sentence, with no quotes, no markdown, no prefix, and no explanation. "
    "Match the exact language of the conversation (Chinese -> Chinese, English -> English). "
    "Keep it concise and natural for an inline ghost-text composer autocomplete (<= 50 Chinese characters or <= 18 English words). "
    "Do not call any tools."
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_SYNC_WAIT_SEC = 120.0
MAX_SAFE_WAIT_SEC = 150.0
MAX_FINISHED_JOBS = 200


def _normalize_token_usage(raw: dict[str, Any] | None) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    input_tokens = int(raw.get("inputTokens") or raw.get("input_tokens") or 0)
    cached_tokens = int(raw.get("cachedInputTokens") or raw.get("cached_input_tokens") or 0)
    output_tokens = int(raw.get("outputTokens") or raw.get("output_tokens") or 0)
    reasoning_tokens = int(raw.get("reasoningOutputTokens") or raw.get("reasoning_output_tokens") or 0)
    total_tokens = int(raw.get("totalTokens") or raw.get("total_tokens") or (input_tokens + output_tokens))
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "reasoning_output_tokens": reasoning_tokens,
        "total_tokens": total_tokens,
    }


def _build_sandbox_policy(sandbox: str) -> dict[str, Any]:
    """Map CLI/config sandbox mode to official codex app-server v2 sandboxPolicy."""
    if sandbox == "read-only":
        return {"type": "readOnly", "networkAccess": True}
    if sandbox == "workspace-write":
        return {
            "type": "workspaceWrite",
            "writableRoots": [],
            "excludeTmpdirEnvVar": False,
            "excludeSlashTmp": False,
            "networkAccess": True,
        }
    if sandbox == "danger-full-access":
        return {"type": "dangerFullAccess"}
    raise ValueError("sandbox must be 'read-only', 'workspace-write', or 'danger-full-access'.")


def _sanitize_suggestion(raw: str | None) -> str:
    """Clean and bound a raw suggestion into crisp single-line composer ghost text."""
    if not isinstance(raw, str):
        return ""
    text = ""
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped:
            text = stripped
            break
    if not text:
        return ""
    quote_pairs = (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"), ("「", "」"), ("`", "`"))
    for _ in range(3):
        before = text
        text = _SUGGEST_PREFIX_RE.sub("", text).strip()
        for lq, rq in quote_pairs:
            if len(text) >= 2 and text.startswith(lq) and text.endswith(rq):
                text = text[len(lq) : -len(rq)].strip()
        if text == before:
            break
    text = re.sub(r"\s+", " ", text).strip()
    if not text or _SUGGEST_REFUSAL_RE.match(text):
        return ""
    if _SUGGEST_CJK_RE.search(text):
        if len(text) > _SUGGEST_MAX_CJK_CHARS:
            clipped = text[:_SUGGEST_MAX_CJK_CHARS]
            best_cut = -1
            for sep in ("。", "？", "！", "，", "；", ",", ".", "?"):
                idx = clipped.rfind(sep)
                if idx >= 8:
                    best_cut = max(best_cut, idx + (1 if sep in ("。", "？", "！", "?", ".") else 0))
            if best_cut > 0:
                text = clipped[:best_cut].strip()
            else:
                text = clipped.rstrip("，、；：,;: ")
    elif len(text) > _SUGGEST_MAX_LATIN_CHARS:
        clipped = text[:_SUGGEST_MAX_LATIN_CHARS]
        sp = clipped.rfind(" ")
        text = (clipped[:sp] if sp >= 16 else clipped).rstrip(",;: ")
    return text


def _compute_suggestion_hash(last_user_text: str, last_assistant_text: str) -> str:
    u = (last_user_text or "").strip()[-400:]
    a = (last_assistant_text or "").strip()[-1200:]
    return hashlib.sha256(f"{u}\x1f{a}".encode("utf-8", errors="ignore")).hexdigest()[:16]


def _pick_suggest_model(
    defaults: dict[str, Any],
    *,
    preferred_model: str | None = None,
) -> tuple[str | None, str, str | None]:
    """Select the fastest available lightweight official model, lowest effort, and priority tier."""
    cached = defaults.get("cached_models") or {}
    chosen: str | None = None
    for keyword in _SUGGEST_FAST_MODEL_KEYWORDS:
        for slug in cached:
            if slug in _SUGGEST_HIDDEN_MODELS:
                continue
            if keyword in slug.lower():
                chosen = slug
                break
        if chosen is not None:
            break
    if chosen is None:
        pref = (preferred_model or "").strip()
        if pref and pref not in _SUGGEST_HIDDEN_MODELS:
            chosen = pref
        else:
            chosen = defaults.get("default_model")

    meta = cached.get(chosen) if isinstance(chosen, str) else None
    supported = (meta.get("supported_reasoning_levels") or []) if isinstance(meta, dict) else []
    effort = "low" if (not supported or "low" in supported) else str(supported[0])

    service_tier: str | None = None
    tiers = (meta.get("service_tiers") or []) if isinstance(meta, dict) else []
    if any(isinstance(t, dict) and t.get("id") == "priority" for t in tiers) or defaults.get("service_tier") == "priority":
        service_tier = "priority"
    return chosen, effort, service_tier


def _normalize_fs_path(raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.expanduser(text)))
    except OSError:
        return os.path.normcase(text)


def _read_native_ambient_suggestion(
    thread_id: str | None,
    cwd: str | None,
    *,
    latest_turn_id: str | None = None,
    latest_turn_ts_ms: int | None = None,
    has_turns: bool = False,
    ambient_dir: Path | None = None,
) -> tuple[str, str]:
    """Read-only lookup of native Codex ambient suggestions under ~/.codex/ambient-suggestions."""
    base = ambient_dir if ambient_dir is not None else (Path.home() / ".codex" / "ambient-suggestions")
    try:
        if not base.is_dir():
            return "", ""
    except OSError:
        return "", ""

    cand_files: list[Path] = []
    try:
        for child in base.iterdir():
            if child.is_file() and child.suffix.lower() == ".json":
                cand_files.append(child)
            elif child.is_dir():
                nested = child / "ambient-suggestions.json"
                if nested.is_file():
                    cand_files.append(nested)
    except OSError:
        return "", ""

    target_tid = (thread_id or "").strip()
    target_cwd = _normalize_fs_path(cwd)
    best_thread_hit: tuple[int, str] | None = None
    best_project_hit: tuple[int, int, str] | None = None

    def _extract_item_text(item: dict[str, Any], *, prefer_title: bool) -> str:
        keys = ("title", "suggestion", "text", "prompt") if prefer_title else ("suggestion", "text", "title", "prompt")
        for key in keys:
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                cleaned = _sanitize_suggestion(val)
                if cleaned:
                    return cleaned
        return ""

    for fp in cand_files:
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue

        gen_ms = data.get("generatedAtMs")
        gen_ts = int(gen_ms) if isinstance(gen_ms, (int, float)) else 0
        current_ids = {str(x) for x in (data.get("currentSuggestionIds") or []) if x}
        suggestions = data.get("suggestions")
        if not isinstance(suggestions, list):
            suggestions = []

        file_tid = str(data.get("threadId") or data.get("thread_id") or "").strip()
        if target_tid and file_tid == target_tid:
            file_turn = str(data.get("sourceTurnId") or data.get("turnId") or "").strip()
            if not latest_turn_id or not file_turn or file_turn == latest_turn_id:
                direct_txt = _extract_item_text(data, prefer_title=False)
                if direct_txt and (best_thread_hit is None or gen_ts >= best_thread_hit[0]):
                    best_thread_hit = (gen_ts, direct_txt)
        if target_tid and suggestions:
            for item in suggestions:
                if not isinstance(item, dict):
                    continue
                item_tid = str(item.get("threadId") or item.get("thread_id") or file_tid).strip()
                if item_tid != target_tid:
                    continue
                status = str(item.get("status") or "pending").lower()
                if status not in {"pending", "active", "ready", ""}:
                    continue
                item_turn = str(item.get("sourceTurnId") or item.get("turnId") or "").strip()
                if latest_turn_id and item_turn and item_turn != latest_turn_id:
                    continue
                txt = _extract_item_text(item, prefer_title=False)
                if not txt:
                    continue
                ts_val = int(item.get("updatedAtMs") or item.get("createdAtMs") or gen_ts or 0)
                if best_thread_hit is None or ts_val >= best_thread_hit[0]:
                    best_thread_hit = (ts_val, txt)

        if target_cwd and suggestions:
            proj_root = _normalize_fs_path(data.get("projectRoot"))
            if not proj_root:
                continue
            if not (target_cwd == proj_root or target_cwd.startswith(proj_root + os.sep)):
                continue
            active_items: list[tuple[int, str]] = []
            for item in suggestions:
                if not isinstance(item, dict):
                    continue
                status = str(item.get("status") or "pending").lower()
                if status not in {"pending", "active", "ready", ""}:
                    continue
                iid = str(item.get("id") or "")
                if current_ids and iid and iid not in current_ids:
                    continue
                ts_val = int(item.get("updatedAtMs") or item.get("createdAtMs") or gen_ts or 0)
                if has_turns:
                    cutoff_ms = (
                        latest_turn_ts_ms - 60_000
                        if latest_turn_ts_ms is not None
                        else int(time.time() * 1000) - 300_000
                    )
                    if max(ts_val, gen_ts) < cutoff_ms:
                        continue
                txt = _extract_item_text(item, prefer_title=True)
                if txt:
                    active_items.append((ts_val, txt))
            if active_items:
                active_items.sort(key=lambda x: x[0], reverse=True)
                top_ts, top_txt = active_items[0]
                cand = (len(proj_root), top_ts, top_txt)
                if best_project_hit is None or (cand[0], cand[1]) > (best_project_hit[0], best_project_hit[1]):
                    best_project_hit = cand

    if best_thread_hit is not None:
        return best_thread_hit[1], "native"
    if best_project_hit is not None:
        return best_project_hit[2], "native"
    return "", ""


def _extract_automation_trigger(raw_output: str) -> tuple[str, int | None]:
    """Extract clean prompt text and optional Unix timestamp from a Codex automation_run heartbeat payload."""
    text = raw_output or ""
    ts_unix: int | None = None
    time_match = _AUTOMATION_TIME_RE.search(text)
    if time_match:
        iso_str = time_match.group(1).strip()
        try:
            ts_unix = int(datetime.fromisoformat(iso_str.replace("Z", "+00:00")).timestamp())
        except ValueError:
            ts_unix = None
    instr_match = _AUTOMATION_INSTR_RE.search(text)
    if instr_match:
        body = instr_match.group(1).strip()
    else:
        body = _AUTOMATION_META_RE.sub("", text)
        body = _HEARTBEAT_TAG_RE.sub("", body).strip()
    return body, ts_unix


def _decode_percent_utf8(text: str) -> str:
    raw = text.encode("utf-8")
    decoded = _PCT_HEX_RE.sub(lambda m: bytes([int(m.group(1), 16)]), raw)
    return decoded.decode("utf-8", errors="replace")


def _normalize_service_tier(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _clean_markdown_target(raw_target: str) -> str:
    target = (raw_target or "").strip()
    if not target:
        return ""
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")].strip()
    else:
        for quote in (' "', " '"):
            idx = target.find(quote)
            if idx > 0 and target.endswith(quote[1]):
                target = target[:idx].strip()
                break
    return target


def _is_remote_url(target: str) -> bool:
    low = (target or "").strip().lower()
    if low.startswith(("http://", "https://", "data:", "blob:", "javascript:", "ftp://")):
        return True
    if low.startswith("file://"):
        return False
    if len(low) >= 2 and low[1] == ":" and low[0].isalpha():
        return False
    return bool(_REMOTE_SCHEME_RE.match(low))


def _normalize_file_uri_path(raw_uri: str, *, is_windows: bool | None = None) -> str:
    rest = raw_uri[7:]
    if rest.lower().startswith("localhost/"):
        rest = rest[9:]
    elif not rest.startswith("/"):
        raise ValueError("Invalid file:// URI: missing leading slash.")
    decoded = _decode_percent_utf8(rest)
    win = (os.name == "nt") if is_windows is None else is_windows
    if win and _WIN_FILE_URI_DRIVE_RE.match(decoded):
        decoded = decoded[1:]
    return decoded


def _build_allowed_image_roots(
    cwd: str | None = None,
    extra_roots: tuple[Path, ...] | list[Path] | None = None,
) -> list[Path]:
    roots: list[Path] = []
    if cwd and cwd.strip():
        cwd_path = Path(cwd).expanduser()
        if cwd_path.exists():
            roots.append(cwd_path.resolve(strict=False))
    roots.append((Path.home() / ".codex").resolve(strict=False))
    roots.append(Path(tempfile.gettempdir()).resolve(strict=False))
    default_cwd = os.environ.get("CODEX_BRIDGE_DEFAULT_CWD", "").strip()
    if default_cwd:
        roots.append(Path(default_cwd).expanduser().resolve(strict=False))
    if extra_roots:
        for root in extra_roots:
            roots.append(Path(root).expanduser().resolve(strict=False))
    return roots


def _resolve_local_image_path(
    raw_path: str,
    cwd: str | None = None,
    *,
    extra_roots: tuple[Path, ...] | list[Path] | None = None,
) -> Path:
    text = (raw_path or "").strip()
    if not text:
        raise ValueError("Image path must be a non-empty string.")
    if "\x00" in text:
        raise ValueError("Image path contains invalid null byte.")
    if _is_remote_url(text):
        raise ValueError("Remote URLs are not permitted; only local image paths are supported.")
    if text.lower().startswith("file://"):
        text = _normalize_file_uri_path(text)
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        if cwd and cwd.strip():
            candidate = Path(cwd).expanduser() / candidate
        else:
            raise ValueError("Relative image path requires cwd.")
    resolved = candidate.resolve(strict=False)
    allowed_roots = _build_allowed_image_roots(cwd=cwd, extra_roots=extra_roots)
    if not any(resolved.is_relative_to(root) for root in allowed_roots):
        raise ValueError("Image path is outside allowed local directories")
    return resolved


def _resolve_font_scale() -> float:
    raw = os.environ.get("CODEX_BRIDGE_FONT_SCALE", "").strip()
    if not raw:
        return 1.0
    try:
        val = float(raw)
    except ValueError:
        return 1.0
    if not math.isfinite(val) or not (_FONT_SCALE_MIN <= val <= _FONT_SCALE_MAX):
        return 1.0
    return round(val, 2)


def _extract_markdown_images(text: str, *, cwd: str | None = None) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _MD_IMAGE_RE.finditer(text or ""):
        alt = (match.group(1) or "").strip()
        target = _clean_markdown_target(match.group(2) or "")
        if not target or target in seen:
            continue
        low = target.lower()
        if low.startswith(("http://", "https://")):
            seen.add(target)
            images.append({"url": target, "alt": alt, "source": "markdown", "is_remote": True})
            continue
        if low.startswith("data:image/"):
            seen.add(target)
            images.append({"url": target, "alt": alt, "source": "markdown", "is_remote": False})
            continue
        path_part = target.split("?", 1)[0].split("#", 1)[0]
        ext = Path(path_part).suffix.lower()
        if ext not in _IMAGE_MIMES:
            continue
        resolved_str = target
        try:
            resolved_str = str(_resolve_local_image_path(target, cwd=cwd))
        except ValueError:
            pass
        if resolved_str in seen:
            continue
        seen.add(target)
        seen.add(resolved_str)
        images.append(
            {
                "path": resolved_str,
                "raw_path": target,
                "alt": alt or Path(path_part).name,
                "source": "markdown",
                "is_remote": False,
            }
        )
    return images


def _read_rollout_metadata(rollout_path: str | None) -> dict[str, Any]:
    """Read real context token usage, model context window, and service_tier from a local Codex rollout JSONL."""
    result: dict[str, Any] = {}
    if not rollout_path or not isinstance(rollout_path, str):
        return result
    path = Path(rollout_path).expanduser()
    if path.suffix.lower() != ".jsonl" or not path.is_file():
        return result
    try:
        file_size = path.stat().st_size
    except OSError:
        return result

    for tail_bytes in (512 * 1024, 2 * 1024 * 1024):
        try:
            with path.open("rb") as fh:
                if file_size > tail_bytes:
                    fh.seek(file_size - tail_bytes)
                    fh.readline()
                chunk = fh.read().decode("utf-8", errors="ignore")
        except OSError:
            return result

        last_token_usage = None
        total_token_usage = None
        model_context_window = None
        service_tier = None
        model = None
        reasoning_effort = None

        for line in chunk.splitlines():
            if (
                "token_count" not in line
                and "thread_settings_applied" not in line
                and "turn_context" not in line
            ):
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            ev_type = obj.get("type")
            pl = obj.get("payload")
            if not isinstance(pl, dict):
                continue
            if ev_type == "event_msg" and pl.get("type") == "token_count":
                info = pl.get("info")
                if isinstance(info, dict):
                    ltu = _normalize_token_usage(info.get("last_token_usage"))
                    if ltu is not None and ltu.get("total_tokens"):
                        last_token_usage = ltu
                    ttu = _normalize_token_usage(info.get("total_token_usage"))
                    if ttu is not None and ttu.get("total_tokens"):
                        total_token_usage = ttu
                    mcw = info.get("model_context_window")
                    if isinstance(mcw, (int, float)) and mcw > 0:
                        model_context_window = int(mcw)
            elif ev_type == "event_msg" and pl.get("type") == "thread_settings_applied":
                ts = pl.get("thread_settings")
                if isinstance(ts, dict):
                    st = ts.get("service_tier")
                    if isinstance(st, str) and st.strip():
                        service_tier = st.strip()
                    m = ts.get("model")
                    if isinstance(m, str) and m.strip():
                        model = m.strip()
                    eff = ts.get("reasoning_effort")
                    if isinstance(eff, str) and eff.strip():
                        reasoning_effort = eff.strip()
            elif ev_type == "turn_context":
                m = pl.get("model")
                if isinstance(m, str) and m.strip():
                    model = m.strip()
                eff = pl.get("effort")
                if isinstance(eff, str) and eff.strip():
                    reasoning_effort = eff.strip()
                st = pl.get("service_tier")
                if isinstance(st, str) and st.strip():
                    service_tier = st.strip()

        if last_token_usage is not None:
            result["last_token_usage"] = last_token_usage
            result["context_tokens"] = int(last_token_usage["total_tokens"])
        if total_token_usage is not None:
            result["total_token_usage"] = total_token_usage
        if model_context_window is not None:
            result["context_window"] = model_context_window
        if service_tier is not None:
            result["service_tier"] = service_tier
        if model is not None:
            result["model"] = model
        if reasoning_effort is not None:
            result["reasoning_effort"] = reasoning_effort

        if ("context_tokens" in result and "service_tier" in result) or file_size <= tail_bytes:
            break
    return result


def _validate_wait(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_SAFE_WAIT_SEC:
        raise ValueError(f"Parameter '{name}' must be a number between 0 and {MAX_SAFE_WAIT_SEC:g}.")
    return float(value)


def _resolve_sync_wait(sync_wait_sec: float | None) -> float:
    if sync_wait_sec is None:
        raw = os.environ.get("CODEX_BRIDGE_SYNC_WAIT_SEC", "").strip()
        try:
            sync_wait_sec = float(raw) if raw else DEFAULT_SYNC_WAIT_SEC
        except ValueError:
            raise ValueError("CODEX_BRIDGE_SYNC_WAIT_SEC must be a number between 0 and 150.") from None
    return _validate_wait(sync_wait_sec, "sync_wait_sec")


def _resolve_timeout(explicit: float | None, fallback: float) -> float:
    if explicit is not None:
        return max(10.0, float(explicit))
    return fallback


def _chmod_owner_only(path: Path, mode: int = 0o600) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


class _JobCancelledError(Exception):
    pass


class _PendingRequest:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: dict[str, Any] | None = None


class CodexBridgeClient:
    """Thread-safe persistent wrapper around official `codex app-server --stdio`."""

    def __init__(self, codex_exe: str | None = None, data_dir: Path | None = None) -> None:
        self._explicit_exe = codex_exe
        self._resolved_exe: str | None = None
        self.data_dir = data_dir or Path(os.environ.get("CODEX_BRIDGE_DATA_DIR", "").strip() or DEFAULT_DATA_DIR)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        _chmod_owner_only(self.data_dir, 0o700)

        self._proc: subprocess.Popen[str] | None = None
        self._lifecycle_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, _PendingRequest] = {}
        self._thread_queues: dict[str, Queue[dict[str, Any] | None]] = {}
        self._threads: dict[str, dict[str, Any]] = {}
        self._thread_locks: dict[str, threading.Lock] = {}
        self._thread_lock_users: dict[str, int] = {}
        self._stderr_tail: deque[str] = deque(maxlen=60)
        self._stderr_thread: threading.Thread | None = None
        self._job_slots = threading.BoundedSemaphore(16)
        self._workspace_locks: dict[str, tuple[threading.Lock, int]] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._job_events: dict[str, threading.Event] = {}
        self._finished_jobs: deque[str] = deque()
        self._job_progress_sinks: dict[str, dict[object, Callable[[str], None]]] = {}
        self._user_agent: str | None = None
        self._account: dict[str, Any] = {}
        self._ask_cwd: str | None = None
        self._quota_cache: tuple[float, dict[str, Any]] | None = None
        self._quota_refreshing = False
        self._native_predictions: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._suggest_cache: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()
        self._suggest_inflight: dict[tuple[str, str], dict[str, Any]] = {}
        self._active_ephemeral_count = 0
        self._ambient_suggestions_dir: Path | None = None

        self.pins = PinStore(self.data_dir / "pins.json")
        self.auto_release = os.environ.get("CODEX_BRIDGE_AUTO_RELEASE", "1").strip().lower() not in {"0", "false", "no"}
        self._quota_cache_path = self.data_dir / "quota_cache.json"
        self._load_quota_disk_cache()
        atexit.register(self.shutdown)

    @property
    def codex_exe(self) -> str:
        if not self._resolved_exe or not os.path.isfile(self._resolved_exe):
            self._resolved_exe = find_codex_exe(self._explicit_exe)
        return self._resolved_exe

    def _public_defaults(self, defaults: dict[str, Any] | None = None) -> dict[str, Any]:
        info = defaults if defaults is not None else read_codex_defaults()
        raw_sb = str(info.get("sandbox_mode") or "").strip()
        sandbox_mode = raw_sb if raw_sb in VALID_SANDBOXES else DEFAULT_SANDBOX_FALLBACK
        return {
            "model": info.get("default_model"),
            "reasoning_effort": info.get("default_reasoning_effort"),
            "service_tier": info.get("service_tier"),
            "sandbox_mode": sandbox_mode,
            "font_scale": _resolve_font_scale(),
            "home_dir": str(Path.home()),
        }

    def _resolve_sandbox(self, sandbox: str | None = None, defaults: dict[str, Any] | None = None) -> str:
        if sandbox is not None and str(sandbox).strip():
            clean = str(sandbox).strip()
            if clean not in VALID_SANDBOXES:
                raise ValueError("sandbox must be 'read-only', 'workspace-write', or 'danger-full-access'.")
            return clean
        info = defaults if defaults is not None else read_codex_defaults()
        raw_sb = str(info.get("sandbox_mode") or "").strip()
        return raw_sb if raw_sb in VALID_SANDBOXES else DEFAULT_SANDBOX_FALLBACK

    def _get_ask_cwd(self) -> str:
        with self._state_lock:
            if not self._ask_cwd or not os.path.isdir(self._ask_cwd):
                self._ask_cwd = tempfile.mkdtemp(prefix="codex-bridge-ask-")
            return self._ask_cwd

    def _resolve_default_write_cwd(self) -> str:
        explicit = os.environ.get("CODEX_BRIDGE_DEFAULT_CWD", "").strip()
        if explicit:
            target = Path(explicit).expanduser()
        else:
            today = datetime.now().strftime("%Y-%m-%d")
            target = self.data_dir / "workspaces" / today
        target.mkdir(parents=True, exist_ok=True)
        return str(target)

    def _allow_api_key(self) -> bool:
        return os.environ.get("CODEX_ALLOW_API_KEY", "").strip().lower() in {"1", "true", "yes"}

    def _build_env(self) -> dict[str, str]:
        if self._allow_api_key():
            return dict(os.environ)
        return {k: v for k, v in os.environ.items() if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}}

    def _send_json(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=True)
        with self._write_lock:
            proc = self._proc
            if proc is None or proc.stdin is None or proc.poll() is not None:
                raise self._app_server_error("Codex app-server process is not running.")
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise self._app_server_error("Codex app-server pipe closed while writing.") from exc

    def _app_server_error(self, message: str, stderr_tail: deque[str] | None = None) -> RuntimeError:
        with self._state_lock:
            tail = "\n".join(self._stderr_tail if stderr_tail is None else stderr_tail)
        if tail:
            message += f"\nCodex app-server stderr:\n{tail}"
        return RuntimeError(message)

    def _read_stderr(self, proc: subprocess.Popen[str], tail: deque[str]) -> None:
        assert proc.stderr is not None
        with proc.stderr:
            for line in proc.stderr:
                with self._state_lock:
                    tail.append(line.rstrip())

    def _reader_loop(self, proc: subprocess.Popen[str], stderr_thread: threading.Thread) -> None:
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._proc is not proc:
                    break
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    event = json.loads(raw_line)
                except ValueError:
                    continue

                if "method" in event and "id" in event:
                    try:
                        self._send_json(
                            {"id": event["id"], "error": {"code": -32601, "message": "Server requests are disabled."}}
                        )
                    except RuntimeError:
                        break
                    continue

                if "id" in event and "method" not in event:
                    req_id = event["id"]
                    with self._state_lock:
                        pending = self._pending.get(req_id)
                    if pending is not None:
                        pending.response = event
                        pending.event.set()
                    continue

                params = event.get("params") or {}
                if event.get("method") == "thread/prediction/updated":
                    self._handle_native_prediction_notification(params)
                thread_id = params.get("threadId")
                if thread_id:
                    with self._state_lock:
                        queue = self._thread_queues.get(thread_id)
                    if queue is not None:
                        queue.put(event)
        finally:
            stderr_thread.join(timeout=0.5)
            with self._state_lock:
                if self._proc is proc:
                    self._notify_disconnected_locked()

    def _notify_disconnected_locked(self) -> None:
        for pending in self._pending.values():
            pending.event.set()
        for queue in self._thread_queues.values():
            queue.put(None)

    def _request(self, method: str, params: dict[str, Any], timeout_sec: float = 30.0) -> dict[str, Any]:
        with self._state_lock:
            req_id = self._next_id
            self._next_id += 1
            pending = _PendingRequest()
            self._pending[req_id] = pending
            stderr_tail = self._stderr_tail

        try:
            self._send_json({"id": req_id, "method": method, "params": params})
            if not pending.event.wait(timeout=timeout_sec):
                raise RuntimeError(f"Codex {method} timed out after {timeout_sec:.0f}s.")
            if pending.response is None:
                raise self._app_server_error(f"Codex app-server closed while waiting for {method}.", stderr_tail)
            if "error" in pending.response:
                err = pending.response["error"]
                raise RuntimeError(f"Codex {method} failed: {err.get('message', err)}")
            return pending.response.get("result") or {}
        finally:
            with self._state_lock:
                self._pending.pop(req_id, None)

    def ensure_started(self) -> None:
        with self._lifecycle_lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            self._start_locked()

    def _start_locked(self) -> None:
        self._terminate_proc_locked()
        with self._state_lock:
            self._clear_threads_locked()
            self._thread_queues.clear()
            self._stderr_tail = deque(maxlen=60)
        self._user_agent = None
        self._account = {}
        exe = self.codex_exe
        env = self._build_env()
        try:
            proc = subprocess.Popen(
                [exe, "app-server", "--stdio"],
                cwd=str(Path.home()),
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            raise self._app_server_error(f"Could not start Codex app-server: {exc}") from exc
        self._proc = proc
        stderr_thread = threading.Thread(target=self._read_stderr, args=(proc, self._stderr_tail), daemon=True)
        self._stderr_thread = stderr_thread
        stderr_thread.start()
        threading.Thread(target=self._reader_loop, args=(proc, stderr_thread), daemon=True).start()

        try:
            init_res = self._request(
                "initialize",
                {"clientInfo": {"name": "local_codex_bridge", "version": __version__}},
                timeout_sec=20.0,
            )
            self._user_agent = init_res.get("userAgent")
            self._send_json({"method": "initialized"})

            acct_res = self._request("account/read", {"refreshToken": False}, timeout_sec=15.0)
            account = acct_res.get("account") or {}
            if not self._allow_api_key() and account.get("type") != "chatgpt":
                raise RuntimeError("Codex did not report an active official ChatGPT login. Run `codex login` first.")
            self._account = account
        except Exception as exc:
            self._terminate_proc_locked()
            message = str(exc).partition("\nCodex app-server stderr:\n")[0]
            raise self._app_server_error(message) from exc

    def _terminate_proc_locked(self) -> None:
        with self._state_lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        except (OSError, subprocess.SubprocessError):
            try:
                proc.kill()
                proc.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                pass
        finally:
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=0.5)
                self._stderr_thread = None
            with self._state_lock:
                self._notify_disconnected_locked()
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    def shutdown(self) -> None:
        with self._lifecycle_lock:
            self._terminate_proc_locked()
            with self._state_lock:
                self._clear_threads_locked()
        if self._ask_cwd and os.path.isdir(self._ask_cwd):
            shutil.rmtree(self._ask_cwd, ignore_errors=True)
            self._ask_cwd = None

    def get_active_jobs(self) -> list[dict[str, Any]]:
        with self._state_lock:
            return [
                self._job_snapshot_locked(j)
                for j in self._jobs.values()
                if j.get("status") in {"running", "cancelling"}
            ]

    def get_panel_state(self) -> dict[str, Any]:
        """Lightweight panel payload returned by codex_open_monitor / codex_open_status."""
        return {
            "ok": True,
            "defaults": self._public_defaults(),
            "pins": self.pins.list(),
            "active_jobs": self.get_active_jobs(),
        }

    def list_models(self) -> dict[str, Any]:
        self.ensure_started()
        defaults = read_codex_defaults()
        live = self._request("model/list", {}, timeout_sec=15.0)
        cached = defaults.get("cached_models") or {}

        models: list[dict[str, Any]] = []
        for entry in live.get("data") or []:
            model_id = entry.get("id") or entry.get("model")
            if not model_id:
                continue
            cache_meta = cached.get(model_id) or {}
            supported = [
                lvl.get("reasoningEffort") or lvl.get("effort")
                for lvl in (entry.get("supportedReasoningEfforts") or [])
                if isinstance(lvl, dict) and (lvl.get("reasoningEffort") or lvl.get("effort"))
            ] or cache_meta.get("supported_reasoning_levels") or []
            live_tiers = [
                {
                    "id": str(t.get("id") or ""),
                    "name": str(t.get("name") or t.get("id") or ""),
                    "description": str(t.get("description") or ""),
                }
                for t in (entry.get("serviceTiers") or [])
                if isinstance(t, dict) and t.get("id")
            ]
            service_tiers = live_tiers or cache_meta.get("service_tiers") or []
            live_speed = [
                str(s) for s in (entry.get("additionalSpeedTiers") or []) if isinstance(s, str) and s.strip()
            ]
            additional_speed_tiers = live_speed or cache_meta.get("additional_speed_tiers") or []
            default_service_tier = entry.get("defaultServiceTier")
            if default_service_tier is None:
                default_service_tier = cache_meta.get("default_service_tier")
            eff_window, raw_window = resolve_model_context_window(model_id, defaults)
            models.append(
                {
                    "id": model_id,
                    "display_name": entry.get("displayName") or cache_meta.get("display_name") or model_id,
                    "description": entry.get("description") or cache_meta.get("description") or "",
                    "default_reasoning_effort": entry.get("defaultReasoningEffort") or cache_meta.get("default_reasoning_level"),
                    "supported_reasoning_efforts": supported,
                    "is_configured_default": model_id == defaults.get("default_model"),
                    "is_default": bool(entry.get("isDefault")),
                    "context_window": cache_meta.get("context_window") or raw_window,
                    "effective_context_window": cache_meta.get("effective_context_window") or eff_window,
                    "effective_context_window_percent": cache_meta.get("effective_context_window_percent") or 95,
                    "service_tiers": service_tiers,
                    "additional_speed_tiers": additional_speed_tiers,
                    "default_service_tier": default_service_tier,
                    "supports_fast_mode": bool(service_tiers or additional_speed_tiers),
                }
            )

        return {
            "codex_exe": self.codex_exe,
            "user_agent": self._user_agent,
            "account": {"type": self._account.get("type"), "plan_type": self._account.get("planType")},
            "defaults": self._public_defaults(defaults),
            "models": models,
        }

    def discover_codex_threads(self, limit: int = 20) -> dict[str, Any]:
        """List recent native Codex conversations via official `thread/list` RPC."""
        self.ensure_started()
        clamped = max(1, min(int(limit), 100))
        res = self._request("thread/list", {"limit": clamped}, timeout_sec=15.0)
        pins_list = self.pins.list()
        pinned_ids = {p["thread_id"] for p in pins_list if p.get("thread_id")}
        threads: list[dict[str, Any]] = []
        for item in res.get("data") or []:
            tid = item.get("id")
            if not tid:
                continue
            threads.append(
                {
                    "thread_id": tid,
                    "name": item.get("name") or "",
                    "preview": (item.get("preview") or "")[:160],
                    "cwd": item.get("cwd") or "",
                    "model": item.get("model"),
                    "reasoning_effort": item.get("reasoningEffort"),
                    "updated_at": item.get("updatedAt"),
                    "pinned": tid in pinned_ids,
                }
            )
        return {
            "count": len(threads),
            "threads": threads,
            "defaults": self._public_defaults(),
            "pins": pins_list,
            "active_jobs": self.get_active_jobs(),
        }

    def manage_pins(
        self,
        action: str,
        *,
        thread_id: str | None = None,
        title: str = "",
        cwd: str = "",
    ) -> dict[str, Any]:
        if action == "list":
            return {"action": "list", "pins": self.pins.list()}
        if action == "pin":
            if not thread_id or not thread_id.strip():
                raise ValueError("thread_id is required when action is 'pin'.")
            entry = self.pins.pin(thread_id, title=title or "", cwd=cwd or "")
            return {"action": "pin", "pin": entry, "pins": self.pins.list()}
        if action == "unpin":
            if not thread_id or not thread_id.strip():
                raise ValueError("thread_id is required when action is 'unpin'.")
            removed = self.pins.unpin(thread_id)
            return {"action": "unpin", "thread_id": thread_id.strip(), "removed": removed, "pins": self.pins.list()}
        raise ValueError("action must be one of: 'list', 'pin', 'unpin'.")

    def run_doctor(self) -> dict[str, Any]:
        defaults = read_codex_defaults()
        allow_api_key = self._allow_api_key()
        report: dict[str, Any] = {
            "ok": False,
            "server_version": __version__,
            "python_version": sys.version.split()[0],
            "protocol": "codex app-server --stdio (local pipe only)",
            "external_proxy": False,
            "network_modules": False,
            "data_dir": str(self.data_dir),
            "auth_mode": "api_key" if allow_api_key else "chatgpt_official",
            "codex_exe": None,
            "account": {},
            "defaults": self._public_defaults(defaults),
            "model_count": 0,
            "pins_count": len(self.pins.list()),
            "ui_files": {},
        }
        errors: list[str] = []
        if sys.version_info < (3, 11):
            errors.append("Python 3.11+ is required.")

        for name in ("sidebar", "dashboard"):
            path = PROJECT_ROOT / "ui" / f"{name}.html"
            exists = path.is_file()
            size = path.stat().st_size if exists else 0
            report["ui_files"][name] = {"path": str(path), "exists": exists, "size_bytes": size}
            if not size:
                errors.append(f"UI file missing or empty: {path}")

        try:
            report["codex_exe"] = self.codex_exe
            self.ensure_started()
            models = self.list_models()
            report["account"] = models["account"]
            report["model_count"] = len(models["models"])
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))

        report["ok"] = not errors
        if errors:
            report["errors"] = errors
        return report

    @contextmanager
    def _thread_turn_lock(self, thread_id: str | None) -> Iterator[None]:
        if not thread_id:
            yield
            return
        with self._state_lock:
            lock = self._thread_locks.get(thread_id)
            if lock is None:
                lock = self._thread_locks[thread_id] = threading.Lock()
            self._thread_lock_users[thread_id] = self._thread_lock_users.get(thread_id, 0) + 1
        try:
            with lock:
                yield
        finally:
            with self._state_lock:
                self._thread_lock_users[thread_id] -= 1
                if not self._thread_lock_users[thread_id]:
                    del self._thread_lock_users[thread_id]
                    if thread_id not in self._threads:
                        self._thread_locks.pop(thread_id, None)

    def _clear_threads_locked(self) -> None:
        self._threads.clear()
        for tid in self._thread_locks.keys() - self._thread_lock_users.keys():
            del self._thread_locks[tid]

    @contextmanager
    def _workspace_lock(self, cwd: str, enabled: bool) -> Iterator[None]:
        if not enabled:
            yield
            return
        key = os.path.normcase(os.path.realpath(cwd))
        with self._state_lock:
            lock, users = self._workspace_locks.get(key, (threading.Lock(), 0))
            self._workspace_locks[key] = (lock, users + 1)
        try:
            with lock:
                yield
        finally:
            with self._state_lock:
                _, users = self._workspace_locks[key]
                if users == 1:
                    del self._workspace_locks[key]
                else:
                    self._workspace_locks[key] = (lock, users - 1)

    def _start_or_resume_thread(
        self,
        *,
        cwd: str,
        sandbox: str,
        model: str | None,
        reasoning_effort: str | None,
        service_tier: str | None = None,
        thread_id: str | None,
    ) -> tuple[str, dict[str, Any]]:
        clean_tier = _normalize_service_tier(service_tier)
        if thread_id:
            with self._state_lock:
                tracked = self._threads.get(thread_id)
            if tracked is not None:
                return thread_id, dict(tracked)
            try:
                resume_params: dict[str, Any] = {"threadId": thread_id}
                if clean_tier:
                    resume_params["serviceTier"] = clean_tier
                resumed = self._request("thread/resume", resume_params, timeout_sec=15.0)
                meta = {
                    "thread_id": thread_id,
                    "model": resumed.get("model"),
                    "reasoning_effort": resumed.get("reasoningEffort"),
                    "service_tier": resumed.get("serviceTier") or clean_tier,
                    "sandbox": (resumed.get("sandbox") or {}).get("type"),
                    "cwd": resumed.get("cwd") or cwd,
                    "created_at": time.time(),
                    "last_used": time.time(),
                    "turn_count": 0,
                }
                with self._state_lock:
                    self._threads[thread_id] = meta
                return thread_id, dict(meta)
            except RuntimeError as exc:
                raise RuntimeError(f"Thread '{thread_id}' could not be resumed: {exc}") from exc

        params: dict[str, Any] = {
            "cwd": cwd,
            "sandbox": sandbox,
            "approvalPolicy": "never",
            "ephemeral": False,
        }
        if model:
            params["model"] = model
        if reasoning_effort:
            params["config"] = {"model_reasoning_effort": reasoning_effort}
        if clean_tier:
            params["serviceTier"] = clean_tier

        started = self._request("thread/start", params, timeout_sec=20.0)
        new_tid = (started.get("thread") or {}).get("id")
        if not new_tid:
            raise RuntimeError("Codex thread/start did not return a thread id.")

        meta = {
            "thread_id": new_tid,
            "model": started.get("model"),
            "reasoning_effort": started.get("reasoningEffort"),
            "service_tier": started.get("serviceTier") or clean_tier,
            "sandbox": (started.get("sandbox") or {}).get("type") or sandbox,
            "cwd": started.get("cwd") or cwd,
            "created_at": time.time(),
            "last_used": time.time(),
            "turn_count": 0,
        }
        with self._state_lock:
            self._threads[new_tid] = meta
        return new_tid, dict(meta)

    def _execute_turn(
        self,
        *,
        prompt: str,
        cwd: str,
        sandbox: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        service_tier: str | None = None,
        thread_id: str | None = None,
        timeout_sec: float = 180.0,
        progress_cb: Any = None,
        milestone_cb: Any = None,
        delta_cb: Any = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        if not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        if cancel_check is not None and cancel_check():
            raise _JobCancelledError
        self.ensure_started()
        t0 = time.monotonic()
        tid, meta = self._start_or_resume_thread(
            cwd=cwd,
            sandbox=sandbox,
            model=model,
            reasoning_effort=reasoning_effort,
            service_tier=service_tier,
            thread_id=thread_id,
        )
        with self._thread_turn_lock(tid if not thread_id else None):
            return self._run_turn(
                tid,
                meta,
                prompt,
                cwd,
                sandbox,
                model,
                reasoning_effort,
                timeout_sec,
                t0,
                progress_cb,
                milestone_cb,
                service_tier=service_tier,
                delta_cb=delta_cb,
                cancel_check=cancel_check,
            )

    def _run_turn(
        self,
        tid: str,
        meta: dict[str, Any],
        prompt: str,
        cwd: str,
        sandbox: str,
        model: str | None,
        reasoning_effort: str | None,
        timeout_sec: float,
        t0: float,
        progress_cb: Any,
        milestone_cb: Any,
        *,
        service_tier: str | None = None,
        delta_cb: Any = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        clean_tier = _normalize_service_tier(service_tier)
        effective_model = model or meta.get("model")
        effective_effort = reasoning_effort or meta.get("reasoning_effort")
        effective_tier = clean_tier or meta.get("service_tier")
        policy = _build_sandbox_policy(sandbox)
        effective_sandbox = policy["type"]

        event_queue: Queue[dict[str, Any] | None] = Queue()
        with self._state_lock:
            self._thread_queues[tid] = event_queue
            self._native_predictions.pop(tid, None)
            stderr_tail = self._stderr_tail

        turn_id: str | None = None
        token_usage: dict[str, int] | None = None
        model_context_window: int | None = None
        try:
            if progress_cb:
                progress_cb(tid, None, effective_model, effective_effort, "inProgress", "会话就绪")
            turn_params: dict[str, Any] = {
                "threadId": tid,
                "input": [{"type": "text", "text": prompt}],
                "sandboxPolicy": policy,
                "cwd": cwd,
                "approvalPolicy": "never",
            }
            if model:
                turn_params["model"] = model
            if reasoning_effort:
                turn_params["effort"] = reasoning_effort
            if clean_tier:
                turn_params["serviceTier"] = clean_tier

            if cancel_check is not None and cancel_check():
                raise _JobCancelledError
            turn_res = self._request("turn/start", turn_params, timeout_sec=20.0)
            turn_id = (turn_res.get("turn") or {}).get("id")
            with self._state_lock:
                if tid in self._threads:
                    self._threads[tid].update(sandbox=effective_sandbox, cwd=cwd)
            if progress_cb:
                progress_cb(tid, turn_id, effective_model, effective_effort, "inProgress", "执行中")

            final_messages: list[str] = []
            all_messages: list[str] = []
            idle_timeout = max(10.0, float(timeout_sec))
            hard_cap = max(idle_timeout * 3.0, 3600.0)
            turn_started = time.monotonic()
            last_activity = turn_started
            last_step = "running"

            while True:
                now = time.monotonic()
                remaining = min((last_activity + idle_timeout) - now, (turn_started + hard_cap) - now)
                if remaining <= 0:
                    self._try_interrupt(tid, turn_id)
                    raise RuntimeError(f"Codex turn timed out (thread_id={tid}, last_step={last_step}).")
                try:
                    event = event_queue.get(timeout=remaining)
                except Empty:
                    self._try_interrupt(tid, turn_id)
                    raise RuntimeError(f"Codex turn timed out (thread_id={tid}, last_step={last_step}).") from None

                if event is None:
                    raise self._app_server_error("Codex app-server closed during turn.", stderr_tail)

                method = event.get("method")
                params = event.get("params") or {}
                if turn_id and params.get("turnId", turn_id) != turn_id:
                    continue
                item = params.get("item") or {}

                if method == "thread/tokenUsage/updated":
                    last_activity = time.monotonic()
                    tu = params.get("tokenUsage") or {}
                    normalized = _normalize_token_usage(tu.get("last") or tu.get("total"))
                    if normalized is not None:
                        token_usage = normalized
                    mcw = tu.get("modelContextWindow")
                    if isinstance(mcw, (int, float)) and mcw > 0:
                        model_context_window = int(mcw)
                elif method in {"item/agentMessage/delta", "item/reasoning/summaryTextDelta", "item/reasoning/textDelta"}:
                    last_activity = time.monotonic()
                    delta = params.get("delta") or ""
                    if isinstance(delta, str) and delta and delta_cb:
                        kind_key = "text" if method == "item/agentMessage/delta" else "thinking"
                        delta_cb(kind_key, delta)
                elif method in {"item/started", "item/completed"}:
                    last_activity = time.monotonic()
                    kind = item.get("type")
                    if not kind:
                        continue
                    completed = method == "item/completed"
                    item_label = _ITEM_LABELS.get(kind, kind)
                    label = f"{'完成' if completed else '开始'} {item_label}"
                    if completed and kind == "agentMessage":
                        text = item.get("text") or ""
                        if text:
                            all_messages.append(text)
                            if item.get("phase") == "final_answer":
                                final_messages.append(text)
                            label = text[:160]
                    last_step = label[:120]
                    if progress_cb:
                        progress_cb(tid, turn_id, effective_model, effective_effort, "inProgress", label)
                    if milestone_cb:
                        milestone_cb(kind, label)
                elif method == "turn/completed":
                    turn = params.get("turn") or {}
                    if turn_id and turn.get("id") and turn.get("id") != turn_id:
                        continue
                    status = turn.get("status")
                    if status == "interrupted":
                        raise _JobCancelledError("Codex turn was interrupted.")
                    if status != "completed":
                        raise RuntimeError(f"Codex turn did not complete cleanly: {turn.get('error') or status}")

                    output_text = "\n\n".join(final_messages or all_messages).strip()
                    if not output_text:
                        raise RuntimeError("Codex completed the turn without returning text.")

                    with self._state_lock:
                        if tid in self._threads:
                            self._threads[tid]["model"] = effective_model
                            self._threads[tid]["reasoning_effort"] = effective_effort
                            self._threads[tid]["service_tier"] = effective_tier
                            self._threads[tid]["last_used"] = time.time()
                            self._threads[tid]["turn_count"] = self._threads[tid].get("turn_count", 0) + 1

                    turn_result: dict[str, Any] = {
                        "status": "completed",
                        "thread_id": tid,
                        "turn_id": turn.get("id") or turn_id,
                        "model": effective_model,
                        "reasoning_effort": effective_effort,
                        "service_tier": effective_tier,
                        "sandbox": effective_sandbox,
                        "cwd": cwd,
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                        "token_usage": token_usage,
                        "text": output_text,
                    }
                    if model_context_window is not None:
                        turn_result["context_window"] = model_context_window
                    return turn_result
        finally:
            with self._state_lock:
                if self._thread_queues.get(tid) is event_queue:
                    self._thread_queues.pop(tid)

    def _try_interrupt(self, thread_id: str, turn_id: str | None) -> str | None:
        if not turn_id:
            return None
        try:
            self._request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout_sec=5.0)
        except RuntimeError as exc:
            return f"Cancellation not confirmed: {exc}"
        return None

    def ask(
        self,
        *,
        prompt: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        service_tier: str | None = None,
        thread_id: str | None = None,
        cwd: str | None = None,
        timeout_sec: float | None = None,
        sync_wait_sec: float | None = None,
        progress_hook: Callable[[str], None] | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        wait_sec = _resolve_sync_wait(sync_wait_sec)
        if deadline is None:
            deadline = time.monotonic() + wait_sec
        effective_cwd = str(Path(cwd).expanduser()) if (cwd and cwd.strip()) else self._get_ask_cwd()
        job, event, sink = self._launch_job(
            mode="ask",
            tool="codex_ask",
            prompt=prompt,
            cwd=effective_cwd,
            sandbox="read-only",
            model=model,
            reasoning_effort=reasoning_effort,
            service_tier=service_tier,
            thread_id=(thread_id or "").strip() or None,
            timeout_sec=_resolve_timeout(timeout_sec, 600.0),
            progress_hook=progress_hook,
        )
        return self._wait_for_job(job, event, sink, wait_sec, deadline, handoff=True)

    def run_task(
        self,
        *,
        prompt: str,
        cwd: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        service_tier: str | None = None,
        sandbox: str | None = None,
        thread_id: str | None = None,
        timeout_sec: float | None = None,
        sync_wait_sec: float | None = None,
        progress_hook: Callable[[str], None] | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        wait_sec = _resolve_sync_wait(sync_wait_sec)
        if deadline is None:
            deadline = time.monotonic() + wait_sec
        effective_sandbox = self._resolve_sandbox(sandbox)
        effective_cwd = str(Path(cwd).expanduser()) if (cwd and cwd.strip()) else self._resolve_default_write_cwd()
        job, event, sink = self._launch_job(
            mode="task",
            tool="codex_run_task",
            prompt=prompt,
            cwd=effective_cwd,
            sandbox=effective_sandbox,
            model=model,
            reasoning_effort=reasoning_effort,
            service_tier=service_tier,
            thread_id=(thread_id or "").strip() or None,
            timeout_sec=_resolve_timeout(timeout_sec, 900.0),
            progress_hook=progress_hook,
        )
        return self._wait_for_job(job, event, sink, wait_sec, deadline, handoff=True)

    def _launch_job(
        self,
        *,
        mode: str,
        tool: str,
        prompt: str,
        cwd: str,
        sandbox: str,
        model: str | None,
        reasoning_effort: str | None,
        service_tier: str | None = None,
        thread_id: str | None,
        timeout_sec: float,
        progress_hook: Callable[[str], None] | None = None,
    ) -> tuple[dict[str, Any], threading.Event, object]:
        if sandbox not in VALID_SANDBOXES:
            raise ValueError("sandbox must be 'read-only', 'workspace-write', or 'danger-full-access'.")
        if not cwd or not os.path.isdir(cwd):
            raise ValueError(f"Working directory does not exist: {cwd}")
        defaults = read_codex_defaults()
        if not self._job_slots.acquire(blocking=False):
            raise RuntimeError("Task capacity reached (16); wait for a task to finish.")

        clean_tier = _normalize_service_tier(service_tier)
        job_id = uuid.uuid4().hex[:10]
        done_event = threading.Event()
        sink = object()
        job: dict[str, Any] = {
            "job_id": job_id,
            "tool": tool,
            "status": "running",
            "cwd": cwd,
            "sandbox": sandbox,
            "model": model or defaults.get("default_model"),
            "reasoning_effort": reasoning_effort or defaults.get("default_reasoning_effort"),
            "service_tier": clean_tier or defaults.get("service_tier"),
            "thread_id": thread_id,
            "turn_id": None,
            "started_at": time.monotonic(),
            "progress_note": "starting",
            "streaming_text": "",
            "thinking_text": "",
            "steps": [],
            "result": None,
            "error": None,
            "exception": None,
        }
        with self._state_lock:
            self._jobs[job_id] = job
            self._job_events[job_id] = done_event
            if progress_hook is not None:
                self._job_progress_sinks[job_id] = {sink: progress_hook}

        def on_progress(tid: str, turn_id: str | None, m: str | None, e: str | None, st: str, note: str | None) -> None:
            with self._state_lock:
                first_turn_id = bool(turn_id and not job["turn_id"])
                if turn_id:
                    job["turn_id"] = turn_id
                cancelled = job["status"] in {"cancelling", "cancelled"}
                job["thread_id"] = tid
                if not cancelled:
                    if m:
                        job["model"] = m
                    if e:
                        job["reasoning_effort"] = e
                    if note:
                        job["progress_note"] = note
                    hooks = tuple(self._job_progress_sinks.get(job_id, {}).values())
            if cancelled:
                if first_turn_id:
                    self._try_interrupt(tid, turn_id)
                return
            if note:
                for hook in hooks:
                    try:
                        hook(note)
                    except Exception:
                        continue

        def on_milestone(kind: str, label: str) -> None:
            with self._state_lock:
                if job["status"] != "running":
                    return
                steps = job["steps"]
                steps.append({"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind, "label": label})
                del steps[:-12]

        def on_delta(kind_key: str, delta: str) -> None:
            with self._state_lock:
                if job["status"] != "running":
                    return
                field = "streaming_text" if kind_key == "text" else "thinking_text"
                cur = job.get(field) or ""
                if len(cur) < 60000:
                    job[field] = cur + delta

        def is_cancelled() -> bool:
            with self._state_lock:
                return job["status"] in {"cancelling", "cancelled"}

        def worker() -> None:
            try:
                lock_ws = mode == "task" and sandbox in {"workspace-write", "danger-full-access"}
                with self._workspace_lock(cwd, lock_ws), self._thread_turn_lock(thread_id):
                    if is_cancelled():
                        raise _JobCancelledError
                    result = self._execute_turn(
                        prompt=prompt,
                        cwd=cwd,
                        sandbox=sandbox,
                        model=model,
                        reasoning_effort=reasoning_effort,
                        service_tier=clean_tier,
                        thread_id=thread_id,
                        timeout_sec=timeout_sec,
                        progress_cb=on_progress,
                        milestone_cb=on_milestone,
                        delta_cb=on_delta,
                        cancel_check=is_cancelled,
                    )
                    with self._state_lock:
                        self._finish_job_locked(job, "completed", result=result, signal_event=False)
            except _JobCancelledError as exc:
                with self._state_lock:
                    self._finish_job_locked(job, "cancelled", exception=exc, signal_event=False)
            except Exception as exc:
                with self._state_lock:
                    self._finish_job_locked(job, "failed", exception=exc, signal_event=False)
            finally:
                done_event.set()
                self._job_slots.release()
            self._release_if_idle()

        threading.Thread(target=worker, daemon=True).start()
        return job, done_event, sink

    def _release_if_idle(self) -> bool:
        """Release the underlying app-server process when idle so Codex Desktop can use the thread."""
        if not self.auto_release:
            return False
        with self._lifecycle_lock:
            with self._state_lock:
                has_active = any(j.get("status") in {"running", "cancelling"} for j in self._jobs.values())
                has_pending = bool(self._pending)
                has_ephemeral = self._active_ephemeral_count > 0
                if has_active or has_pending or has_ephemeral or self._proc is None:
                    return False
            self._terminate_proc_locked()
            with self._state_lock:
                self._clear_threads_locked()
            return True

    def _finish_job_locked(
        self,
        job: dict[str, Any],
        status: str,
        *,
        result: dict[str, Any] | None = None,
        exception: Exception | None = None,
        signal_event: bool = True,
    ) -> None:
        if job["status"] not in {"running", "cancelling"}:
            return
        job_id = job["job_id"]
        job["finished_at"] = time.monotonic()
        job.update(status=status, result=result, error=str(exception) if exception is not None else None, exception=exception)
        fields = result or {}
        for key in ("model", "reasoning_effort", "service_tier", "thread_id", "turn_id"):
            if key in fields:
                job[key] = fields[key]
        self._job_progress_sinks.pop(job_id, None)
        self._finished_jobs.append(job_id)
        if len(self._finished_jobs) > MAX_FINISHED_JOBS:
            oldest = self._finished_jobs.popleft()
            del self._jobs[oldest]
            del self._job_events[oldest]
        if signal_event:
            self._job_events[job_id].set()

    @staticmethod
    def _job_elapsed_ms(job: dict[str, Any]) -> int:
        return int((job.get("finished_at", time.monotonic()) - job["started_at"]) * 1000)

    def _job_snapshot_locked(self, job: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "job_id",
            "status",
            "model",
            "reasoning_effort",
            "service_tier",
            "sandbox",
            "thread_id",
            "turn_id",
            "cwd",
            "progress_note",
            "streaming_text",
            "thinking_text",
            "result",
            "error",
        )
        snap = {k: job.get(k) for k in keys}
        snap["elapsed_ms"] = self._job_elapsed_ms(job)
        snap["steps"] = [dict(step) for step in job["steps"]]
        return snap

    def _wait_for_job(
        self,
        job: dict[str, Any],
        event: threading.Event,
        sink: object,
        wait_sec: float,
        deadline: float,
        *,
        handoff: bool = False,
    ) -> dict[str, Any]:
        try:
            event.wait(timeout=max(0.0, min(wait_sec, deadline - time.monotonic())))
            with self._state_lock:
                if not handoff:
                    return self._job_snapshot_locked(job)
                if job["status"] == "completed":
                    return job["result"]
                if job["status"] in {"failed", "interrupted"}:
                    raise job.get("exception") or RuntimeError(job["error"] or "Task interrupted.")
                if job["status"] == "cancelled":
                    raise RuntimeError("Task was cancelled.")
                snap = self._job_snapshot_locked(job)
                for k in ("result", "error", "turn_id"):
                    snap.pop(k, None)
                return {
                    **snap,
                    "handoff": True,
                    "tool": job["tool"],
                    "next_action": (
                        f"Task is still running in background. Call codex_task_status("
                        f"job_id='{job['job_id']}', action='wait') to continue waiting, "
                        f"action='status' to inspect progress, or action='cancel' to interrupt."
                    ),
                }
        finally:
            with self._state_lock:
                sinks = self._job_progress_sinks.get(job["job_id"])
                if sinks is not None:
                    sinks.pop(sink, None)
                    if not sinks:
                        del self._job_progress_sinks[job["job_id"]]

    def task_status(
        self,
        job_id: str,
        *,
        wait_sec: float = 0.0,
        progress_hook: Callable[[str], None] | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        wait_sec = _validate_wait(wait_sec, "wait_sec")
        if deadline is None:
            deadline = time.monotonic() + wait_sec
        sink = object()
        with self._state_lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise ValueError(f"Unknown job_id: {job_id}")
            event = self._job_events[job_id]
            if wait_sec == 0 or (job["status"] not in {"running", "cancelling"} and event.is_set()):
                return self._job_snapshot_locked(job)
            if progress_hook is not None:
                self._job_progress_sinks.setdefault(job_id, {})[sink] = progress_hook
        return self._wait_for_job(job, event, sink, wait_sec, deadline)

    def cancel_task(self, job_id: str) -> dict[str, Any]:
        with self._state_lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise ValueError(f"Unknown job_id: {job_id}")
            if job["status"] != "running":
                return self._job_snapshot_locked(job)
            tid, turn_id = job["thread_id"], job["turn_id"]
            job["status"] = "cancelling"
        if tid and turn_id:
            err = self._try_interrupt(tid, turn_id)
            if err:
                with self._state_lock:
                    job["error"] = err
        return self.task_status(job_id)

    def _load_quota_disk_cache(self) -> None:
        try:
            if not self._quota_cache_path.is_file():
                return
            data = json.loads(self._quota_cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("available"):
                age = max(0.0, time.time() - float(data.get("fetched_at") or 0))
                self._quota_cache = (time.monotonic() - age, data)
        except (OSError, ValueError):
            pass

    def _save_quota_disk_cache(self, payload: dict[str, Any]) -> None:
        if not payload.get("available"):
            return
        try:
            self._quota_cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._quota_cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            _chmod_owner_only(tmp)
            tmp.replace(self._quota_cache_path)
        except OSError:
            pass

    def get_cached_rate_limits(self) -> dict[str, Any] | None:
        if self._allow_api_key():
            return {"available": False, "mode": "api_key", "primary": None, "secondary": None}
        with self._state_lock:
            cached = self._quota_cache
        return dict(cached[1]) if cached is not None else None

    def _fetch_rate_limits_live(self) -> dict[str, Any]:
        now = time.monotonic()
        try:
            self.ensure_started()
            raw = self._request("account/rateLimits/read", {}, timeout_sec=15.0)
            rl = raw.get("rateLimits") or {}

            def _fmt(win: dict[str, Any] | None) -> dict[str, Any] | None:
                if not isinstance(win, dict):
                    return None
                used = int(win.get("usedPercent") or 0)
                return {
                    "used_percent": max(0, min(100, used)),
                    "remaining_percent": max(0, min(100, 100 - used)),
                    "window_minutes": int(win.get("windowDurationMins") or 0),
                    "resets_at": win.get("resetsAt"),
                }

            primary = _fmt(rl.get("primary"))
            secondary = _fmt(rl.get("secondary"))
            payload: dict[str, Any] = {
                "available": bool(primary or secondary),
                "mode": "chatgpt_official",
                "plan_type": rl.get("planType") or self._account.get("planType"),
                "primary": primary,
                "secondary": secondary,
                "fetched_at": int(time.time()),
            }
        except (OSError, RuntimeError) as exc:
            payload = {
                "available": False,
                "mode": "unavailable",
                "reason": str(exc),
                "primary": None,
                "secondary": None,
                "plan_type": self._account.get("planType"),
            }
        with self._state_lock:
            if payload.get("available") or self._quota_cache is None:
                self._quota_cache = (now, payload)
        self._save_quota_disk_cache(payload)
        return dict(payload)

    def get_quota(self, *, refresh: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if self._allow_api_key():
            return self.get_cached_rate_limits() or {}
        with self._state_lock:
            cached = self._quota_cache
            refreshing = self._quota_refreshing
        if not refresh and cached is not None:
            if now - cached[0] < 60.0:
                return dict(cached[1])
            if not refreshing:
                with self._state_lock:
                    self._quota_refreshing = True

                def _bg() -> None:
                    try:
                        self._fetch_rate_limits_live()
                    finally:
                        with self._state_lock:
                            self._quota_refreshing = False

                threading.Thread(target=_bg, daemon=True).start()
            return dict(cached[1])
        return self._fetch_rate_limits_live()

    # Interactive UI Chat Helpers (Native Thread Only, App-Only)

    def app_chat_send(
        self,
        *,
        prompt: str,
        thread_id: str | None = None,
        sandbox: str | None = None,
        cwd: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        service_tier: str | None = None,
    ) -> dict[str, Any]:
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("prompt must be a non-empty string.")
        effective_sandbox = self._resolve_sandbox(sandbox)
        effective_tid = (thread_id or "").strip() or None

        raw_cwd = (cwd or "").strip()
        if raw_cwd:
            effective_cwd = str(Path(raw_cwd).expanduser())
        else:
            tracked_cwd = ""
            if effective_tid:
                with self._state_lock:
                    tracked = self._threads.get(effective_tid)
                    if tracked and tracked.get("cwd") and os.path.isdir(str(tracked["cwd"])):
                        tracked_cwd = str(tracked["cwd"])
            effective_cwd = tracked_cwd or self._resolve_default_write_cwd()

        effective_model = (model or "").strip() or None
        effective_effort = (reasoning_effort or "").strip() or None
        effective_tier = _normalize_service_tier(service_tier)

        job, _, _ = self._launch_job(
            mode="task" if effective_sandbox != "read-only" else "ask",
            tool="codex_app_chat_send",
            prompt=clean_prompt,
            cwd=effective_cwd,
            sandbox=effective_sandbox,
            model=effective_model,
            reasoning_effort=effective_effort,
            service_tier=effective_tier,
            thread_id=effective_tid,
            timeout_sec=1800.0,
        )
        with self._state_lock:
            snap = self._job_snapshot_locked(job)

        return {
            "job": snap,
            "thread_id": snap.get("thread_id"),
            "cwd": effective_cwd,
            "sandbox": effective_sandbox,
        }

    def app_chat_poll(self, *, job_id: str) -> dict[str, Any]:
        return {"job": self.task_status(job_id=job_id, wait_sec=0.0)}

    def app_chat_cancel(self, *, job_id: str) -> dict[str, Any]:
        return {"job": self.cancel_task(job_id=job_id)}

    def load_local_image(
        self,
        path: str,
        *,
        cwd: str | None = None,
        max_edge: int = 1400,
    ) -> dict[str, Any]:
        """Load a local image file as a base64 data URI, scaling large raster images via sips or ImageMagick."""
        try:
            resolved = _resolve_local_image_path(path, cwd=cwd, extra_roots=(self.data_dir,))
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "path": path}

        ext = resolved.suffix.lower()
        mime = _IMAGE_MIMES.get(ext)
        if not mime:
            return {
                "ok": False,
                "error": f"Unsupported image extension '{ext or '(none)'}'. Allowed: .png, .jpg, .jpeg, .webp, .gif, .svg.",
                "path": str(resolved),
            }

        try:
            st = resolved.stat()
        except OSError:
            return {"ok": False, "error": f"Image file not found: {resolved}", "path": str(resolved)}

        if not stat.S_ISREG(st.st_mode):
            return {"ok": False, "error": f"Path is not a regular file: {resolved}", "path": str(resolved)}

        orig_size = st.st_size
        if orig_size <= 0:
            return {"ok": False, "error": f"Image file is empty: {resolved}", "path": str(resolved)}
        if orig_size > _IMAGE_MAX_INPUT_BYTES:
            return {"ok": False, "error": f"Image file is too large ({orig_size} bytes).", "path": str(resolved)}

        edge = max(160, min(int(max_edge), 2000))
        scaled = False
        out_mime = mime
        try:
            raw_bytes = resolved.read_bytes()
        except OSError as exc:
            return {"ok": False, "error": f"Unable to read image file: {exc}", "path": str(resolved)}

        if ext == ".svg":
            if len(raw_bytes) > _IMAGE_MAX_RAW_BYTES:
                return {"ok": False, "error": f"SVG exceeds {_IMAGE_MAX_RAW_BYTES} byte limit.", "path": str(resolved)}
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            return {
                "ok": True,
                "data_uri": f"data:{out_mime};base64,{b64}",
                "mime": out_mime,
                "name": resolved.name,
                "path": str(resolved),
                "bytes": len(raw_bytes),
                "original_bytes": orig_size,
                "scaled": False,
            }

        out_bytes = raw_bytes
        scaler_available = False
        if len(raw_bytes) > _IMAGE_SCALE_THRESHOLD_BYTES:
            sips_bin = (
                shutil.which("sips") or ("/usr/bin/sips" if os.path.isfile("/usr/bin/sips") else None)
                if sys.platform == "darwin"
                else None
            )
            im_bin = None
            if not sips_bin:
                im_bin = shutil.which("magick") or (shutil.which("convert") if sys.platform != "win32" else None)

            if sips_bin or im_bin:
                scaler_available = True
                with tempfile.TemporaryDirectory(prefix="codex-img-") as td:
                    td_path = Path(td)
                    candidates: list[tuple[int, str, int | None]] = []
                    if ext == ".png":
                        candidates.append((edge, "png", None))
                    candidates.extend(
                        [
                            (edge, "jpeg", 82),
                            (min(edge, 1000), "jpeg", 72),
                            (min(edge, 720), "jpeg", 64),
                        ]
                    )
                    best_bytes: bytes | None = None
                    best_mime = out_mime
                    for idx, (cand_edge, fmt, quality) in enumerate(candidates):
                        out_file = td_path / f"scaled_{idx}.{'jpg' if fmt == 'jpeg' else fmt}"
                        if sips_bin:
                            cmd = [sips_bin, "-Z", str(cand_edge), "-s", "format", fmt]
                            if quality is not None:
                                cmd.extend(["-s", "formatOptions", str(quality)])
                            cmd.extend([str(resolved), "--out", str(out_file)])
                        else:
                            assert im_bin is not None
                            cmd = [im_bin, str(resolved), "-auto-orient", "-resize", f"{cand_edge}x{cand_edge}>"]
                            if quality is not None:
                                cmd.extend(["-quality", str(quality)])
                            cmd.append(str(out_file))
                        try:
                            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
                        except (OSError, subprocess.SubprocessError):
                            break
                        if proc.returncode != 0 or not out_file.is_file():
                            continue
                        cand_data = out_file.read_bytes()
                        if not cand_data:
                            continue
                        cand_mime = "image/jpeg" if fmt == "jpeg" else "image/png"
                        if best_bytes is None or len(cand_data) < len(best_bytes):
                            best_bytes = cand_data
                            best_mime = cand_mime
                        if len(cand_data) <= _IMAGE_SCALE_THRESHOLD_BYTES + 50 * 1024:
                            best_bytes = cand_data
                            best_mime = cand_mime
                            break
                    if best_bytes is not None and len(best_bytes) < len(raw_bytes):
                        out_bytes = best_bytes
                        out_mime = best_mime
                        scaled = True

        if len(out_bytes) > _IMAGE_MAX_RAW_BYTES:
            if not scaler_available:
                err_msg = (
                    f"Image exceeds {_IMAGE_MAX_RAW_BYTES} byte transport limit ({len(out_bytes)} bytes). "
                    "Automatic resizing requires macOS sips or ImageMagick (magick/convert)."
                )
            else:
                err_msg = f"Image still exceeds {_IMAGE_MAX_RAW_BYTES} byte transport limit ({len(out_bytes)} bytes)."
            return {
                "ok": False,
                "error": err_msg,
                "path": str(resolved),
                "original_bytes": orig_size,
            }

        b64 = base64.b64encode(out_bytes).decode("ascii")
        return {
            "ok": True,
            "data_uri": f"data:{out_mime};base64,{b64}",
            "mime": out_mime,
            "name": resolved.name,
            "path": str(resolved),
            "bytes": len(out_bytes),
            "original_bytes": orig_size,
            "scaled": scaled,
        }

    def read_codex_thread(
        self,
        thread_id: str,
        *,
        max_turns: int = 40,
        before_turn: int | None = None,
    ) -> dict[str, Any]:
        """Read real turns, images, citations, steps, and real context usage from a Codex thread."""
        self.ensure_started()
        res = self._request("thread/read", {"threadId": thread_id, "includeTurns": True}, timeout_sec=15.0)
        thread = res.get("thread") or res
        turns = thread.get("turns") or []
        total_turns = len(turns)
        limit = max(1, min(int(max_turns), 200))
        end_idx = total_turns if before_turn is None else max(0, min(int(before_turn), total_turns))
        start_idx = max(0, end_idx - limit)
        sliced = turns[start_idx:end_idx]

        defaults = read_codex_defaults()
        rollout_meta = _read_rollout_metadata(thread.get("path"))
        thread_cwd = thread.get("cwd") or ""
        thread_model = thread.get("model") or rollout_meta.get("model") or defaults.get("default_model") or ""
        thread_effort = (
            thread.get("reasoningEffort")
            or rollout_meta.get("reasoning_effort")
            or defaults.get("default_reasoning_effort")
            or ""
        )
        thread_tier = (
            thread.get("serviceTier")
            or rollout_meta.get("service_tier")
            or defaults.get("service_tier")
            or ""
        )

        def _parse_turn(turn: dict[str, Any], abs_idx: int) -> list[dict[str, Any]]:
            turn_id = turn.get("id") or f"turn_{abs_idx}"
            started_at = turn.get("startedAt")
            completed_at = turn.get("completedAt")
            duration_ms = turn.get("durationMs")
            if duration_ms is None and isinstance(started_at, (int, float)) and isinstance(completed_at, (int, float)):
                duration_ms = max(0, int((completed_at - started_at) * 1000))
            turn_tier = turn.get("serviceTier") or thread_tier

            items = turn.get("items") or []
            user_parts: list[str] = []
            user_images: list[dict[str, Any]] = []
            user_img_seen: set[str] = set()
            is_scheduled = False
            reasoning_parts: list[str] = []
            final_parts: list[str] = []
            all_agent_parts: list[str] = []
            citations: list[dict[str, Any]] = []
            generated_images: list[dict[str, Any]] = []
            steps: list[dict[str, Any]] = []

            for item in items:
                if not isinstance(item, dict):
                    continue
                itype = item.get("type")
                if itype == "userMessage":
                    for block in item.get("content") or []:
                        if not isinstance(block, dict):
                            continue
                        btype = block.get("type")
                        if btype == "text" or ("text" in block and btype is None):
                            txt = block.get("text")
                            if isinstance(txt, str) and txt.strip():
                                user_parts.append(txt)
                                for img in _extract_markdown_images(txt, cwd=thread_cwd):
                                    key = img.get("path") or img.get("url") or ""
                                    if key and key not in user_img_seen:
                                        user_img_seen.add(key)
                                        user_images.append(img)
                        elif btype == "localImage":
                            ipath = (block.get("path") or "").strip()
                            if ipath and ipath not in user_img_seen:
                                user_img_seen.add(ipath)
                                user_images.append(
                                    {
                                        "path": ipath,
                                        "alt": Path(ipath).name,
                                        "source": "localImage",
                                        "is_remote": False,
                                    }
                                )
                        elif btype == "image":
                            url = (block.get("url") or "").strip()
                            if url and url not in user_img_seen:
                                user_img_seen.add(url)
                                is_rem = url.lower().startswith(("http://", "https://"))
                                entry: dict[str, Any] = {
                                    "alt": "image",
                                    "source": "image",
                                    "is_remote": is_rem,
                                }
                                if url.lower().startswith("data:image/") or is_rem:
                                    entry["url"] = url
                                else:
                                    entry["path"] = url
                                user_images.append(entry)
                elif itype == "functionCallOutput" and (
                    item.get("kind") == "automation" or item.get("name") == "automation_run"
                ):
                    is_scheduled = True
                    auto_text, auto_ts = _extract_automation_trigger(str(item.get("output") or ""))
                    if auto_text:
                        user_parts.append(auto_text)
                    if started_at is None:
                        if auto_ts is not None:
                            started_at = auto_ts
                        elif isinstance(item.get("startedAtMs"), (int, float)):
                            started_at = int(item["startedAtMs"] // 1000)
                    continue
                elif itype == "reasoning":
                    for s in item.get("summary") or []:
                        if isinstance(s, str) and s.strip():
                            reasoning_parts.append(s.strip())
                        elif isinstance(s, dict) and isinstance(s.get("text"), str) and s["text"].strip():
                            reasoning_parts.append(s["text"].strip())
                elif itype == "agentMessage":
                    txt = item.get("text") or ""
                    if txt.strip():
                        all_agent_parts.append(txt)
                        if item.get("phase") == "final_answer":
                            final_parts.append(txt)
                        elif item.get("phase") == "commentary":
                            steps.append({"kind": "commentary", "label": txt.strip()[:160]})
                    mem_cite = item.get("memoryCitation")
                    if isinstance(mem_cite, dict):
                        thread_ids = [str(t) for t in (mem_cite.get("threadIds") or []) if t]
                        for c_ent in mem_cite.get("entries") or []:
                            if not isinstance(c_ent, dict):
                                continue
                            citations.append(
                                {
                                    "path": c_ent.get("path") or "",
                                    "line_start": c_ent.get("lineStart"),
                                    "line_end": c_ent.get("lineEnd"),
                                    "note": c_ent.get("note") or "",
                                    "thread_ids": thread_ids,
                                }
                            )
                elif itype == "commandExecution":
                    cmd = (item.get("command") or "").strip()
                    steps.append(
                        {
                            "kind": "commandExecution",
                            "label": _ITEM_LABELS["commandExecution"],
                            "command": cmd[:220],
                            "exit_code": item.get("exitCode"),
                            "duration_ms": item.get("durationMs"),
                            "status": item.get("status") or "",
                        }
                    )
                elif itype == "fileChange":
                    changes = []
                    for ch in (item.get("changes") or [])[:20]:
                        if not isinstance(ch, dict):
                            continue
                        ck = ch.get("kind")
                        ck_str = ck.get("type") if isinstance(ck, dict) else str(ck or "")
                        changes.append({"path": ch.get("path") or "", "kind": ck_str})
                    steps.append(
                        {
                            "kind": "fileChange",
                            "label": _ITEM_LABELS["fileChange"],
                            "files": changes,
                            "status": item.get("status") or "",
                        }
                    )
                elif itype == "imageView":
                    vpath = (item.get("path") or "").strip()
                    steps.append({"kind": "imageView", "label": _ITEM_LABELS["imageView"], "path": vpath})
                elif itype == "imageGeneration":
                    spath = (item.get("savedPath") or "").strip()
                    steps.append(
                        {
                            "kind": "imageGeneration",
                            "label": _ITEM_LABELS["imageGeneration"],
                            "path": spath,
                            "status": item.get("status") or "",
                        }
                    )
                    if spath and Path(spath).suffix.lower() in _IMAGE_MIMES:
                        rev = (item.get("revisedPrompt") or "").strip()
                        generated_images.append(
                            {
                                "path": spath,
                                "alt": (rev[:80] if rev else Path(spath).name),
                                "source": "imageGeneration",
                                "is_remote": False,
                            }
                        )
                elif itype == "webSearch":
                    steps.append(
                        {
                            "kind": "webSearch",
                            "label": _ITEM_LABELS["webSearch"],
                            "query": (item.get("query") or "")[:160],
                        }
                    )
                elif itype == "mcpToolCall":
                    steps.append(
                        {
                            "kind": "mcpToolCall",
                            "label": _ITEM_LABELS["mcpToolCall"],
                            "server": item.get("server") or "",
                            "tool": item.get("tool") or "",
                            "duration_ms": item.get("durationMs"),
                            "status": item.get("status") or "",
                        }
                    )
                elif itype:
                    steps.append({"kind": str(itype), "label": _ITEM_LABELS.get(str(itype), str(itype))})

            turn_msgs: list[dict[str, Any]] = []
            if user_parts or user_images:
                turn_msgs.append(
                    {
                        "id": f"{turn_id}_u",
                        "turn_id": turn_id,
                        "turn_index": abs_idx,
                        "role": "user",
                        "text": "\n".join(user_parts),
                        "images": user_images,
                        "is_scheduled": is_scheduled,
                        "started_at": started_at,
                        "ts_unix": started_at,
                    }
                )
            assistant_text = "\n\n".join(final_parts or all_agent_parts).strip()
            assistant_images = _extract_markdown_images(assistant_text, cwd=thread_cwd)
            seen_a_imgs = {img.get("path") or img.get("url") for img in assistant_images}
            for gimg in generated_images:
                if gimg.get("path") and gimg["path"] not in seen_a_imgs:
                    seen_a_imgs.add(gimg["path"])
                    assistant_images.append(gimg)

            turn_err = turn.get("error")
            if assistant_text or assistant_images or turn_err:
                turn_msgs.append(
                    {
                        "id": f"{turn_id}_a",
                        "turn_id": turn_id,
                        "turn_index": abs_idx,
                        "role": "assistant",
                        "text": assistant_text,
                        "images": assistant_images,
                        "citations": citations,
                        "started_at": started_at,
                        "completed_at": completed_at,
                        "ts_unix": completed_at or started_at,
                        "duration_ms": duration_ms,
                        "service_tier": turn_tier,
                        "reasoning": "\n".join(reasoning_parts),
                        "steps": steps,
                        "error": str(turn_err) if turn_err else None,
                    }
                )
            return turn_msgs

        turn_groups: list[tuple[int, list[dict[str, Any]]]] = []
        for offset, turn in enumerate(sliced):
            abs_idx = start_idx + offset
            turn_groups.append((abs_idx, _parse_turn(turn, abs_idx)))

        while len(turn_groups) > 1:
            flat_check = [m for _, grp in turn_groups for m in grp]
            if len(json.dumps(flat_check, ensure_ascii=False).encode("utf-8")) <= _MAX_THREAD_PAYLOAD_BYTES:
                break
            turn_groups.pop(0)
            start_idx = turn_groups[0][0]

        messages = [m for _, grp in turn_groups for m in grp]

        eff_window, raw_window = resolve_model_context_window(thread_model, defaults)
        context_window = rollout_meta.get("context_window") or eff_window

        context_tokens: int | None = rollout_meta.get("context_tokens")
        context_tokens_estimated = False
        if context_tokens is None:
            est_chars = sum(len(m.get("text") or "") + len(m.get("reasoning") or "") for m in messages)
            context_tokens = int(est_chars / 2.2)
            context_tokens_estimated = True

        used_pct = round(min(100.0, (context_tokens / context_window) * 100.0), 1) if context_window > 0 else 0.0
        resolved_tid = thread.get("id") or thread_id

        initial_suggestion = ""
        initial_suggestion_source = ""
        if before_turn is None or end_idx == total_turns:
            latest_turn_id: str | None = None
            latest_turn_ts_ms: int | None = None
            last_user_text = ""
            last_assistant_text = ""
            if turns:
                last_raw_turn = turns[-1]
                if isinstance(last_raw_turn, dict):
                    latest_turn_id = str(last_raw_turn.get("id") or "") or None
                    ts_sec = last_raw_turn.get("completedAt") or last_raw_turn.get("startedAt")
                    if isinstance(ts_sec, (int, float)) and ts_sec > 0:
                        latest_turn_ts_ms = int(ts_sec * 1000)
            for m in reversed(messages):
                role = m.get("role")
                txt = (m.get("text") or "").strip()
                if role == "assistant" and not last_assistant_text and txt:
                    last_assistant_text = txt
                elif role == "user" and not last_user_text and txt:
                    last_user_text = txt
                if last_user_text and last_assistant_text:
                    break
            initial_suggestion, initial_suggestion_source = self._lookup_tier1_suggestion(
                thread_id=resolved_tid,
                cwd=thread_cwd,
                latest_turn_id=latest_turn_id,
                latest_turn_ts_ms=latest_turn_ts_ms,
                has_turns=total_turns > 0,
                last_user_text=last_user_text,
                last_assistant_text=last_assistant_text,
                check_cache=True,
            )

        return {
            "thread_id": resolved_tid,
            "name": thread.get("name") or thread.get("preview") or "",
            "preview": (thread.get("preview") or "")[:200],
            "cwd": thread_cwd,
            "model": thread_model,
            "reasoning_effort": thread_effort,
            "service_tier": thread_tier,
            "total_turns": total_turns,
            "returned_turns": len(turn_groups),
            "start_turn_index": start_idx,
            "has_more": start_idx > 0,
            "context_tokens": context_tokens,
            "context_tokens_estimated": context_tokens_estimated,
            "context_window": context_window,
            "context_window_raw": raw_window,
            "context_limit": context_window,
            "context_used_percent": used_pct,
            "last_token_usage": rollout_meta.get("last_token_usage"),
            "total_token_usage": rollout_meta.get("total_token_usage"),
            "initial_suggestion": initial_suggestion,
            "initial_suggestion_source": initial_suggestion_source,
            "messages": messages,
        }

    # Ghost-Text Follow-up Suggestion Helpers (App-only, Memory-Only, Zero Disk Pollution)

    def _handle_native_prediction_notification(self, params: dict[str, Any]) -> None:
        if not isinstance(params, dict):
            return
        tid = str(params.get("threadId") or "").strip()
        if not tid:
            return
        source_turn_id = str(params.get("sourceTurnId") or "").strip()
        res = params.get("result")
        if not isinstance(res, dict):
            return
        rtype = res.get("type")
        with self._state_lock:
            if rtype == "completed":
                clean = _sanitize_suggestion(res.get("text"))
                if clean:
                    self._native_predictions[tid] = {
                        "text": clean,
                        "source_turn_id": source_turn_id,
                        "updated_at": time.monotonic(),
                    }
                    self._native_predictions.move_to_end(tid)
                    while len(self._native_predictions) > _SUGGEST_CACHE_MAX:
                        self._native_predictions.popitem(last=False)
                else:
                    existing = self._native_predictions.get(tid)
                    if existing and (not source_turn_id or existing.get("source_turn_id") == source_turn_id):
                        self._native_predictions.pop(tid, None)
            elif rtype == "failed":
                existing = self._native_predictions.get(tid)
                if existing and (not source_turn_id or existing.get("source_turn_id") == source_turn_id):
                    self._native_predictions.pop(tid, None)

    def _lookup_tier1_suggestion(
        self,
        *,
        thread_id: str | None = None,
        cache_scope: str | None = None,
        cwd: str | None = None,
        latest_turn_id: str | None = None,
        latest_turn_ts_ms: int | None = None,
        has_turns: bool = False,
        last_user_text: str = "",
        last_assistant_text: str = "",
        check_cache: bool = True,
    ) -> tuple[str, str]:
        now = time.monotonic()
        tid = (thread_id or "").strip()
        if tid:
            with self._state_lock:
                pred = self._native_predictions.get(tid)
                if pred is not None:
                    if now - float(pred.get("updated_at") or 0.0) > _SUGGEST_CACHE_TTL_SEC:
                        self._native_predictions.pop(tid, None)
                    else:
                        src_turn = pred.get("source_turn_id") or ""
                        if not latest_turn_id or not src_turn or src_turn == latest_turn_id:
                            self._native_predictions.move_to_end(tid)
                            text = str(pred.get("text") or "")
                            if text:
                                return text, "native"

        is_active_chat = bool(has_turns or (last_assistant_text or "").strip() or (last_user_text or "").strip())
        if not is_active_chat:
            ambient_text, ambient_src = _read_native_ambient_suggestion(
                tid or None,
                cwd,
                latest_turn_id=latest_turn_id,
                latest_turn_ts_ms=latest_turn_ts_ms,
                has_turns=False,
                ambient_dir=self._ambient_suggestions_dir,
            )
            if ambient_text:
                return ambient_text, ambient_src

        if check_cache and (last_user_text or last_assistant_text):
            scope = cache_scope or tid or "__anon__"
            msg_hash = _compute_suggestion_hash(last_user_text, last_assistant_text)
            cache_key = (scope, msg_hash)
            with self._state_lock:
                cached = self._suggest_cache.get(cache_key)
                if cached is not None:
                    ts, entry = cached
                    if now - ts > _SUGGEST_CACHE_TTL_SEC:
                        self._suggest_cache.pop(cache_key, None)
                    else:
                        self._suggest_cache.move_to_end(cache_key)
                        text = str(entry.get("suggestion") or "")
                        if text:
                            return text, "cache"
        return "", ""

    def _put_suggest_cache(self, cache_key: tuple[str, str], entry: dict[str, Any]) -> None:
        with self._state_lock:
            self._suggest_cache[cache_key] = (time.monotonic(), dict(entry))
            self._suggest_cache.move_to_end(cache_key)
            while len(self._suggest_cache) > _SUGGEST_CACHE_MAX:
                self._suggest_cache.popitem(last=False)

    def _run_ephemeral_suggestion(
        self,
        *,
        context_turns: list[tuple[str, str]],
        preferred_model: str | None,
        timeout_sec: float,
        inflight: dict[str, Any],
    ) -> tuple[str, str]:
        """Run a lightweight ephemeral read-only prediction turn without touching history or main job slots."""
        deadline = time.monotonic() + timeout_sec
        cancel_event: threading.Event = inflight["cancel_event"]
        if cancel_event.is_set():
            return "", ""

        self.ensure_started()
        defaults = read_codex_defaults()
        model, effort, service_tier = _pick_suggest_model(defaults, preferred_model=preferred_model)
        ask_cwd = self._get_ask_cwd()

        lines: list[str] = []
        for role, raw_txt in context_turns[-4:]:
            clean_txt = (raw_txt or "").strip()
            if not clean_txt:
                continue
            if role == "user":
                lines.append(f"User: {clean_txt[:400]}")
            else:
                lines.append(f"Assistant: {clean_txt[-1200:]}")
        prompt_text = "\n\n".join(lines).strip()
        if not prompt_text:
            return "", ""

        start_params: dict[str, Any] = {
            "cwd": ask_cwd,
            "sandbox": "read-only",
            "approvalPolicy": "never",
            "ephemeral": True,
            "config": {"model_reasoning_effort": effort, "mcp_servers": {}},
            "baseInstructions": _SUGGEST_BASE_INSTRUCTIONS,
        }
        if model:
            start_params["model"] = model
        if service_tier:
            start_params["serviceTier"] = service_tier

        rem = deadline - time.monotonic()
        if rem <= 0.5 or cancel_event.is_set():
            return "", ""

        started = self._request("thread/start", start_params, timeout_sec=min(8.0, rem))
        ephemeral_tid = str((started.get("thread") or {}).get("id") or "").strip()
        used_model = str(started.get("model") or model or "")
        if not ephemeral_tid:
            return "", ""

        event_queue: Queue[dict[str, Any] | None] = Queue()
        with self._state_lock:
            self._thread_queues[ephemeral_tid] = event_queue
            inflight["ephemeral_tid"] = ephemeral_tid

        ephemeral_turn_id: str | None = None
        try:
            rem = deadline - time.monotonic()
            if rem <= 0.5 or cancel_event.is_set():
                return "", ""

            turn_params: dict[str, Any] = {
                "threadId": ephemeral_tid,
                "input": [{"type": "text", "text": prompt_text}],
                "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
                "cwd": ask_cwd,
                "approvalPolicy": "never",
                "effort": effort,
            }
            if model:
                turn_params["model"] = model
            if service_tier:
                turn_params["serviceTier"] = service_tier

            turn_res = self._request("turn/start", turn_params, timeout_sec=min(8.0, rem))
            ephemeral_turn_id = str((turn_res.get("turn") or {}).get("id") or "").strip() or None
            with self._state_lock:
                inflight["ephemeral_turn_id"] = ephemeral_turn_id

            final_messages: list[str] = []
            all_messages: list[str] = []
            while True:
                if cancel_event.is_set():
                    self._try_interrupt(ephemeral_tid, ephemeral_turn_id)
                    return "", used_model
                rem = deadline - time.monotonic()
                if rem <= 0:
                    self._try_interrupt(ephemeral_tid, ephemeral_turn_id)
                    return "", used_model
                try:
                    event = event_queue.get(timeout=min(0.25, rem))
                except Empty:
                    continue
                if event is None:
                    return "", used_model

                method = event.get("method")
                params = event.get("params") or {}
                if ephemeral_turn_id and params.get("turnId", ephemeral_turn_id) != ephemeral_turn_id:
                    continue
                if method == "item/completed":
                    item = params.get("item") or {}
                    if item.get("type") == "agentMessage":
                        txt = item.get("text") or ""
                        if isinstance(txt, str) and txt.strip():
                            all_messages.append(txt)
                            if item.get("phase") == "final_answer":
                                final_messages.append(txt)
                elif method == "turn/completed":
                    turn = params.get("turn") or {}
                    if ephemeral_turn_id and turn.get("id") and turn.get("id") != ephemeral_turn_id:
                        continue
                    if turn.get("status") != "completed":
                        return "", used_model
                    raw_out = "\n".join(final_messages or all_messages).strip()
                    return _sanitize_suggestion(raw_out), used_model
        finally:
            with self._state_lock:
                if self._thread_queues.get(ephemeral_tid) is event_queue:
                    self._thread_queues.pop(ephemeral_tid, None)

    def suggest_reply(
        self,
        *,
        thread_id: str | None = None,
        last_assistant_text: str | None = None,
        last_user_text: str | None = None,
        cwd: str | None = None,
        force: bool = False,
        timeout_sec: float = _SUGGEST_DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        """Return a short ghost-text follow-up reply suggestion without polluting history or main task slots."""
        t0 = time.monotonic()
        tid = (thread_id or "").strip() or None
        resolved_cwd = (cwd or "").strip()
        user_text = (last_user_text or "").strip()
        asst_text = (last_assistant_text or "").strip()
        clamped_timeout = max(1.0, min(float(timeout_sec), 30.0))

        context_turns: list[tuple[str, str]] = []
        latest_turn_id: str | None = None
        latest_turn_ts_ms: int | None = None
        preferred_model: str | None = None
        has_turns = bool(user_text or asst_text)

        def _fail() -> dict[str, Any]:
            return {
                "ok": False,
                "suggestion": "",
                "source": "",
                "cached": False,
                "thread_id": tid or "",
                "duration_ms": int((time.monotonic() - t0) * 1000),
            }

        try:
            if not asst_text and tid:
                try:
                    tr = self.read_codex_thread(tid, max_turns=2)
                    if not resolved_cwd and tr.get("cwd"):
                        resolved_cwd = str(tr["cwd"]).strip()
                    if not preferred_model and tr.get("model"):
                        preferred_model = str(tr["model"]).strip() or None
                    if tr.get("total_turns"):
                        has_turns = True
                    msgs = tr.get("messages") or []
                    for m in msgs[-4:]:
                        role = m.get("role")
                        txt = (m.get("text") or "").strip()
                        if role in {"user", "assistant"} and txt:
                            context_turns.append((role, txt))
                        if m.get("turn_id"):
                            latest_turn_id = str(m["turn_id"])
                        ts_u = m.get("completed_at") or m.get("ts_unix") or m.get("started_at")
                        if isinstance(ts_u, (int, float)) and ts_u > 0:
                            latest_turn_ts_ms = int(ts_u * 1000)
                    for role, txt in reversed(context_turns):
                        if role == "assistant" and not asst_text:
                            asst_text = txt
                        elif role == "user" and not user_text:
                            user_text = txt
                except Exception:
                    pass

            if not context_turns:
                if user_text:
                    context_turns.append(("user", user_text))
                if asst_text:
                    context_turns.append(("assistant", asst_text))

            cache_scope = tid or "__anon__"
            msg_hash = _compute_suggestion_hash(user_text, asst_text) if (user_text or asst_text) else ""

            if not force:
                sugg, src = self._lookup_tier1_suggestion(
                    thread_id=tid,
                    cache_scope=cache_scope,
                    cwd=resolved_cwd,
                    latest_turn_id=latest_turn_id,
                    latest_turn_ts_ms=latest_turn_ts_ms,
                    has_turns=has_turns,
                    last_user_text=user_text,
                    last_assistant_text=asst_text,
                    check_cache=True,
                )
                if sugg:
                    return {
                        "ok": True,
                        "suggestion": sugg,
                        "source": src,
                        "cached": src == "cache",
                        "thread_id": tid or "",
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                    }

            if not asst_text:
                return _fail()

            inflight_key = (cache_scope, msg_hash)
            stale_to_interrupt: list[tuple[str | None, str | None]] = []
            existing_inflight: dict[str, Any] | None = None
            own_inflight: dict[str, Any] | None = None

            with self._state_lock:
                if not force and inflight_key in self._suggest_inflight:
                    existing_inflight = self._suggest_inflight[inflight_key]
                else:
                    if cache_scope != "__anon__":
                        for other_key, other_entry in list(self._suggest_inflight.items()):
                            if other_key[0] == cache_scope and (other_key != inflight_key or force):
                                other_entry["cancel_event"].set()
                                stale_to_interrupt.append(
                                    (other_entry.get("ephemeral_tid"), other_entry.get("ephemeral_turn_id"))
                                )
                    own_inflight = {
                        "event": threading.Event(),
                        "cancel_event": threading.Event(),
                        "ephemeral_tid": None,
                        "ephemeral_turn_id": None,
                        "result": None,
                    }
                    self._suggest_inflight[inflight_key] = own_inflight
                    self._active_ephemeral_count += 1

            for stale_tid, stale_turn in stale_to_interrupt:
                if stale_tid and stale_turn:
                    self._try_interrupt(stale_tid, stale_turn)

            if existing_inflight is not None:
                existing_inflight["event"].wait(timeout=clamped_timeout)
                shared = existing_inflight.get("result")
                if isinstance(shared, dict) and shared.get("ok") and shared.get("suggestion"):
                    out = dict(shared)
                    out["cached"] = True
                    out["source"] = "cache"
                    out["duration_ms"] = int((time.monotonic() - t0) * 1000)
                    return out
                return _fail()

            assert own_inflight is not None
            result_payload: dict[str, Any] = _fail()
            try:
                suggestion, used_model = self._run_ephemeral_suggestion(
                    context_turns=context_turns,
                    preferred_model=preferred_model,
                    timeout_sec=clamped_timeout,
                    inflight=own_inflight,
                )
                if suggestion:
                    result_payload = {
                        "ok": True,
                        "suggestion": suggestion,
                        "source": "ephemeral",
                        "cached": False,
                        "thread_id": tid or "",
                        "model": used_model,
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                    }
                    self._put_suggest_cache(inflight_key, result_payload)
                else:
                    result_payload = _fail()
                return result_payload
            finally:
                with self._state_lock:
                    own_inflight["result"] = result_payload
                    own_inflight["event"].set()
                    if self._suggest_inflight.get(inflight_key) is own_inflight:
                        self._suggest_inflight.pop(inflight_key, None)
                    self._active_ephemeral_count = max(0, self._active_ephemeral_count - 1)
                self._release_if_idle()
        except Exception:
            return _fail()
