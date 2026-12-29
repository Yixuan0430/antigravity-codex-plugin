"""Minimal persistent local store for pinned native Codex threads.

Stores pinned official `thread_id` entries in `data/pins.json` and smoothly
migrates any legacy `data/sessions.json` entries on first load.
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import threading
from typing import Any


def _chmod_owner_only(path: Path, mode: int = 0o600) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


class PinStore:
    """Thread-safe JSON-backed store of pinned native Codex threads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._pins: dict[str, dict[str, Any]] = {}
        self._load_locked()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now().astimezone().isoformat(timespec="seconds")

    def _load_locked(self) -> None:
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._pins = {
                        str(tid).strip(): {
                            "thread_id": str(v.get("thread_id") or tid).strip(),
                            "title": str(v.get("title") or ""),
                            "cwd": str(v.get("cwd") or ""),
                            "pinned_at": str(v.get("pinned_at") or ""),
                        }
                        for tid, v in raw.items()
                        if isinstance(v, dict) and str(v.get("thread_id") or tid).strip()
                    }
                    return
            except (OSError, ValueError):
                self._pins = {}
                return

        # Smooth one-time migration from legacy data/sessions.json
        legacy_path = self.path.parent / "sessions.json"
        if legacy_path.is_file():
            try:
                legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                legacy = None
            if isinstance(legacy, dict):
                now = self._now_iso()
                migrated: dict[str, dict[str, Any]] = {}
                for key, item in legacy.items():
                    if not isinstance(item, dict):
                        continue
                    tid = str(item.get("thread_id") or "").strip()
                    if not tid:
                        continue
                    migrated[tid] = {
                        "thread_id": tid,
                        "title": str(item.get("name") or key or ""),
                        "cwd": str(item.get("cwd") or ""),
                        "pinned_at": str(item.get("updated_at") or item.get("created_at") or now),
                    }
                if migrated:
                    self._pins = migrated
                    try:
                        self._save_locked()
                    except OSError:
                        pass

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._pins, ensure_ascii=False, indent=2), encoding="utf-8")
        _chmod_owner_only(tmp)
        tmp.replace(self.path)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            items = [dict(v) for v in self._pins.values()]
        items.sort(key=lambda x: x.get("pinned_at") or "", reverse=True)
        return items

    def pinned_ids(self) -> set[str]:
        with self._lock:
            return set(self._pins.keys())

    def pin(self, thread_id: str, title: str = "", cwd: str = "") -> dict[str, Any]:
        tid = (thread_id or "").strip()
        if not tid:
            raise ValueError("thread_id must be non-empty.")
        now = self._now_iso()
        with self._lock:
            existing = self._pins.get(tid) or {}
            entry = {
                "thread_id": tid,
                "title": (title or "").strip() or existing.get("title") or "",
                "cwd": (cwd or "").strip() or existing.get("cwd") or "",
                "pinned_at": now,
            }
            self._pins[tid] = entry
            self._save_locked()
            return dict(entry)

    def unpin(self, thread_id: str) -> bool:
        tid = (thread_id or "").strip()
        if not tid:
            return False
        with self._lock:
            removed = self._pins.pop(tid, None) is not None
            if removed:
                self._save_locked()
            return removed
