"""Local official OpenAI Codex binary discovery and non-sensitive defaults reader.

Security guarantees:
- Only reads `~/.codex/config.toml` (model/reasoning defaults & WindowsApps path)
  and `~/.codex/models_cache.json` (model metadata).
- Never reads `auth.json`, cookies, OAuth tokens, keychains, or credentials.
- Zero network modules or external HTTP calls.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from typing import Any


_WINDOWS_APPX_RE = re.compile(
    r"([A-Za-z]:[\\/]+Program Files[\\/]+WindowsApps[\\/]+OpenAI\.Codex_[^\\/\"']+)",
    re.IGNORECASE,
)
_VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")


def _parse_version_tuple(text: str) -> tuple[int, ...]:
    match = _VERSION_RE.search(text)
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def _query_appx_install_location() -> str | None:
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-AppxPackage OpenAI.Codex).InstallLocation",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    location = proc.stdout.strip()
    return location or None


def _extract_windowsapps_root_from_config(config_path: Path) -> str | None:
    if not config_path.is_file():
        return None
    try:
        raw = config_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    match = _WINDOWS_APPX_RE.search(raw)
    if not match:
        return None
    return os.path.normpath(match.group(1))


def find_codex_exe(
    explicit_path: str | None = None,
    *,
    config_path: Path | None = None,
    appx_location_fn: Any = _query_appx_install_location,
) -> str:
    """Resolve the local official OpenAI Codex binary path."""
    candidates: list[str] = []

    if explicit_path:
        candidates.append(explicit_path)

    env_bin = os.environ.get("CODEX_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)

    if sys.platform == "win32":
        cfg_file = config_path or (Path.home() / ".codex" / "config.toml")
        cfg_root = _extract_windowsapps_root_from_config(cfg_file)
        if cfg_root:
            candidates.append(str(Path(cfg_root) / "app" / "resources" / "codex.exe"))

        appx_root = appx_location_fn()
        if appx_root:
            candidates.append(str(Path(appx_root) / "app" / "resources" / "codex.exe"))

        glob_hits = glob.glob(r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe")
        candidates.extend(sorted(glob_hits, key=_parse_version_tuple, reverse=True))
        candidates.append(str(Path.home() / ".codex" / ".sandbox-bin" / "codex.exe"))

    which_bin = shutil.which("codex")
    if which_bin:
        candidates.append(which_bin)

    if sys.platform != "win32":
        home = Path.home()
        candidates.extend(
            [
                str(home / ".local" / "bin" / "codex"),
                "/opt/homebrew/bin/codex",
                "/usr/local/bin/codex",
                str(home / ".npm-global" / "bin" / "codex"),
                "/Applications/Codex.app/Contents/Resources/codex",
                "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
            ]
        )

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.normpath(candidate)

    raise FileNotFoundError(
        "Unable to locate official Codex binary. Install OpenAI Codex or set CODEX_BIN."
    )


def read_codex_defaults(codex_home: Path | None = None) -> dict[str, Any]:
    """Read default model, reasoning effort, and cached model metadata from ~/.codex."""
    base = codex_home or (Path.home() / ".codex")
    config_path = base / "config.toml"
    cache_path = base / "models_cache.json"

    defaults: dict[str, Any] = {
        "default_model": None,
        "default_reasoning_effort": None,
        "service_tier": None,
        "sandbox_mode": None,
        "cached_models": {},
    }

    if config_path.is_file():
        try:
            parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))
            defaults["default_model"] = parsed.get("model")
            defaults["default_reasoning_effort"] = parsed.get("model_reasoning_effort")
            defaults["service_tier"] = parsed.get("service_tier")
            defaults["sandbox_mode"] = parsed.get("sandbox_mode")
        except (OSError, tomllib.TOMLDecodeError):
            pass

    if cache_path.is_file():
        try:
            cache_data = json.loads(cache_path.read_text(encoding="utf-8"))
            for item in cache_data.get("models", []):
                slug = item.get("slug")
                if not slug:
                    continue
                raw_ctx = item.get("context_window")
                ctx_window = int(raw_ctx) if isinstance(raw_ctx, (int, float)) and raw_ctx > 0 else None
                raw_eff_pct = item.get("effective_context_window_percent")
                eff_pct = int(raw_eff_pct) if isinstance(raw_eff_pct, (int, float)) and 0 < raw_eff_pct <= 100 else 100
                eff_window = int(ctx_window * eff_pct // 100) if ctx_window else None
                raw_tiers = item.get("service_tiers") or []
                service_tiers = [
                    {
                        "id": str(t.get("id") or ""),
                        "name": str(t.get("name") or t.get("id") or ""),
                        "description": str(t.get("description") or ""),
                    }
                    for t in raw_tiers
                    if isinstance(t, dict) and t.get("id")
                ]
                add_speed = [str(s) for s in (item.get("additional_speed_tiers") or []) if isinstance(s, str) and s.strip()]
                defaults["cached_models"][slug] = {
                    "slug": slug,
                    "display_name": item.get("display_name") or slug,
                    "description": item.get("description") or "",
                    "default_reasoning_level": item.get("default_reasoning_level"),
                    "supported_reasoning_levels": [
                        lvl.get("reasoningEffort") or lvl.get("effort")
                        for lvl in (item.get("supported_reasoning_levels") or [])
                        if isinstance(lvl, dict) and (lvl.get("reasoningEffort") or lvl.get("effort"))
                    ],
                    "context_window": ctx_window,
                    "effective_context_window_percent": eff_pct,
                    "effective_context_window": eff_window,
                    "service_tiers": service_tiers,
                    "additional_speed_tiers": add_speed,
                    "default_service_tier": item.get("default_service_tier"),
                    "input_modalities": [
                        str(m) for m in (item.get("input_modalities") or ["text", "image"]) if isinstance(m, str)
                    ],
                }
        except (OSError, ValueError):
            pass

    return defaults


def resolve_model_context_window(
    model: str | None,
    defaults: dict[str, Any] | None = None,
) -> tuple[int, int]:
    """Return (effective_context_window, raw_context_window) for a model slug."""
    info = defaults if defaults is not None else read_codex_defaults()
    cached = info.get("cached_models") or {}
    target_slug = (model or info.get("default_model") or "").strip()
    meta = cached.get(target_slug) if target_slug else None
    if meta is None and target_slug:
        lower = target_slug.lower()
        for slug, entry in cached.items():
            if slug.lower() == lower:
                meta = entry
                break
    if isinstance(meta, dict):
        raw_ctx = meta.get("context_window")
        eff_ctx = meta.get("effective_context_window")
        if isinstance(raw_ctx, int) and raw_ctx > 0:
            return (eff_ctx if isinstance(eff_ctx, int) and eff_ctx > 0 else raw_ctx, raw_ctx)
    return (258400, 272000)
