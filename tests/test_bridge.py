"""Unit and security-boundary tests for the streamlined Antigravity-Codex Bridge."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge.client import (
    DEFAULT_SANDBOX_FALLBACK,
    CodexBridgeClient,
    _build_sandbox_policy,
    _normalize_file_uri_path,
    _pick_suggest_model,
    _sanitize_suggestion,
)
from bridge.discovery import find_codex_exe, read_codex_defaults, resolve_model_context_window
from bridge.sessions import PinStore
import run_server


FORBIDDEN_NET_MODULES = {
    "urllib",
    "urllib3",
    "http",
    "requests",
    "httpx",
    "aiohttp",
    "socket",
    "websocket",
    "websockets",
    "ftplib",
    "smtplib",
}

EXPECTED_MODEL_TOOLS = {
    "codex_ask",
    "codex_run_task",
    "codex_task_status",
    "codex_open_monitor",
    "codex_open_status",
}

EXPECTED_APP_TOOLS = {
    "codex_app_discover_threads",
    "codex_app_read_thread",
    "codex_app_chat_send",
    "codex_app_chat_poll",
    "codex_app_chat_cancel",
    "codex_app_models",
    "codex_app_quota",
    "codex_app_pins",
    "codex_app_load_image",
    "codex_app_suggest_reply",
}

REMOVED_LEGACY_TOOLS = {
    "codex_list_models",
    "codex_discover_threads",
    "codex_manage_sessions",
    "codex_start_task",
    "codex_cancel_task",
    "codex_manage_threads",
    "codex_get_telemetry",
    "codex_clear_telemetry",
    "codex_app_health",
    "codex_app_threads",
    "codex_app_sessions",
    "codex_app_chat_list",
    "codex_app_chat_get",
    "codex_app_chat_open_thread",
    "codex_app_chat_delete",
}


def _load_install_module():
    install_path = ROOT / "install.py"
    if not install_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("codex_bridge_install", install_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSecurityBoundaries(unittest.TestCase):
    def test_no_network_imports_in_python_source(self) -> None:
        py_files = [
            p
            for p in (ROOT / "run_server.py", ROOT / "install.py", *(ROOT / "bridge").glob("*.py"))
            if p.is_file()
        ]
        self.assertGreaterEqual(len(py_files), 4)
        for path in py_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, FORBIDDEN_NET_MODULES, f"Forbidden import {top} in {path}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, FORBIDDEN_NET_MODULES, f"Forbidden from-import {top} in {path}")

    def test_no_hardcoded_pii_in_mcp_config(self) -> None:
        cfg_path = ROOT / "mcp_config.json"
        self.assertTrue(cfg_path.is_file(), "mcp_config.json must be present in both repos")
        raw = cfg_path.read_text(encoding="utf-8")
        self.assertNotRegex(raw, r"/Users/|C:\\\\Users\\\\|/home/")
        data = json.loads(raw)
        srv = data["mcpServers"]["codex"]
        self.assertEqual(srv["command"], "${PLUGIN_ROOT}/bin/codex-bridge-server")
        self.assertNotIn("CODEX_BIN", srv.get("env", {}))

    def test_api_keys_stripped_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = CodexBridgeClient(data_dir=Path(td))
            with mock.patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "sk-secret", "CODEX_API_KEY": "ck-secret", "CODEX_ALLOW_API_KEY": ""},
                clear=False,
            ):
                env = c._build_env()
                self.assertNotIn("OPENAI_API_KEY", env)
                self.assertNotIn("CODEX_API_KEY", env)
            with mock.patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "sk-secret", "CODEX_ALLOW_API_KEY": "1"},
                clear=False,
            ):
                env_allowed = c._build_env()
                self.assertEqual(env_allowed.get("OPENAI_API_KEY"), "sk-secret")

    def test_auto_release_defaults_on_and_respects_activity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = CodexBridgeClient(data_dir=Path(td))
            self.assertTrue(c.auto_release)
            self.assertFalse(c._release_if_idle())

            fake_proc = mock.MagicMock()
            fake_proc.poll.return_value = None
            fake_proc.stdin = None
            fake_proc.stdout = None
            c._proc = fake_proc

            c._active_ephemeral_count = 1
            self.assertFalse(c._release_if_idle())
            self.assertIs(c._proc, fake_proc)

            c._active_ephemeral_count = 0
            self.assertTrue(c._release_if_idle())
            self.assertIsNone(c._proc)
            fake_proc.terminate.assert_called_once()

    def test_no_external_urls_or_network_apis_in_ui(self) -> None:
        for html_file in (ROOT / "ui").glob("*.html"):
            text = html_file.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https?://", f"Unexpected external URL in {html_file}")
            self.assertNotRegex(text, r"\bfetch\s*\(|XMLHttpRequest|WebSocket|sendBeacon", f"Network API in {html_file}")

    def test_ui_postmessage_origin_and_source_validation(self) -> None:
        for html_file in (ROOT / "ui").glob("*.html"):
            text = html_file.read_text(encoding="utf-8")
            self.assertIn("ev.source !== window.parent", text, f"Missing ev.source check in {html_file}")
            self.assertIn("trustedHostOrigin", text, f"Missing trustedHostOrigin pinning in {html_file}")
            self.assertIn('origin !== "null"', text, f"Missing opaque-origin guard in {html_file}")
            self.assertIn("origin !== trustedHostOrigin", text, f"Missing origin rejection check in {html_file}")
            self.assertIn('trustedHostOrigin || "*"', text, f"Missing pinned outbound targetOrigin in {html_file}")
            self.assertNotRegex(
                text,
                r'window\.parent\.postMessage\([^)]*,\s*"\*"\s*\)',
                f"Direct wildcard postMessage should go through postToHost in {html_file}",
            )

    def test_sidebar_to_file_uri_cross_platform_encoding(self) -> None:
        text = (ROOT / "ui" / "sidebar.html").read_text(encoding="utf-8")
        self.assertIn("encodeURIComponent(seg)", text)
        self.assertIn('/^[A-Za-z]:$/.test(seg)', text)
        self.assertIn('.replace(/^\\/+/, "")', text)
        self.assertNotIn("encodeURI(norm)", text)


class TestDiscovery(unittest.TestCase):
    def test_find_codex_exe_macos_linux_fallback_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            local_codex = fake_home / ".local" / "bin" / "codex"
            local_codex.parent.mkdir(parents=True, exist_ok=True)
            local_codex.write_text("#!/bin/sh\n", encoding="utf-8")

            with (
                mock.patch.dict(os.environ, {"CODEX_BIN": ""}, clear=False),
                mock.patch("bridge.discovery.sys.platform", "darwin"),
                mock.patch("bridge.discovery.shutil.which", return_value=None),
                mock.patch("bridge.discovery.Path.home", return_value=fake_home),
            ):
                found = find_codex_exe()
                self.assertEqual(found, os.path.normpath(str(local_codex)))

            # Fallback to /Applications/Codex.app when ~/.local/bin/codex does not exist
            app_bundle_bin = "/Applications/Codex.app/Contents/Resources/codex"
            with (
                mock.patch.dict(os.environ, {"CODEX_BIN": ""}, clear=False),
                mock.patch("bridge.discovery.sys.platform", "darwin"),
                mock.patch("bridge.discovery.shutil.which", return_value=None),
                mock.patch("bridge.discovery.Path.home", return_value=fake_home / "empty_home"),
                mock.patch("bridge.discovery.os.path.isfile", side_effect=lambda p: p == app_bundle_bin),
            ):
                self.assertEqual(find_codex_exe(), os.path.normpath(app_bundle_bin))

            # Fallback to /opt/homebrew/bin/codex on macOS/Linux
            brew_bin = "/opt/homebrew/bin/codex"
            with (
                mock.patch.dict(os.environ, {"CODEX_BIN": ""}, clear=False),
                mock.patch("bridge.discovery.sys.platform", "linux"),
                mock.patch("bridge.discovery.shutil.which", return_value=None),
                mock.patch("bridge.discovery.Path.home", return_value=fake_home / "empty_home"),
                mock.patch("bridge.discovery.os.path.isfile", side_effect=lambda p: p == brew_bin),
            ):
                self.assertEqual(find_codex_exe(), os.path.normpath(brew_bin))


class TestMcpToolSurface(unittest.TestCase):
    def test_exact_15_mcp_tools_and_visibility(self) -> None:
        res_tools = run_server.handle_message(None, {"method": "tools/list"})  # type: ignore[arg-type]
        tools = res_tools["tools"]
        self.assertEqual(len(tools), 15)

        by_name = {t["name"]: t for t in tools}
        all_names = set(by_name.keys())
        self.assertEqual(all_names, EXPECTED_MODEL_TOOLS | EXPECTED_APP_TOOLS)
        self.assertTrue(all_names.isdisjoint(REMOVED_LEGACY_TOOLS))

        model_visible = {
            name for name, t in by_name.items() if t.get("_meta", {}).get("ui", {}).get("visibility") != ["app"]
        }
        app_only = {
            name for name, t in by_name.items() if t.get("_meta", {}).get("ui", {}).get("visibility") == ["app"]
        }
        self.assertEqual(model_visible, EXPECTED_MODEL_TOOLS)
        self.assertEqual(app_only, EXPECTED_APP_TOOLS)

        # Verify codex_run_task destructiveHint annotation
        self.assertTrue(by_name["codex_run_task"]["annotations"]["destructiveHint"])

        # Verify codex_task_status schema
        ts_props = by_name["codex_task_status"]["inputSchema"]["properties"]
        self.assertEqual(ts_props["action"]["enum"], ["status", "wait", "cancel"])
        self.assertEqual(ts_props["wait_sec"]["minimum"], 5)
        self.assertEqual(ts_props["wait_sec"]["maximum"], run_server.MAX_SAFE_WAIT_SEC)

        # Verify UI entrypoints
        mon_meta = by_name["codex_open_monitor"]["_meta"]
        self.assertEqual(mon_meta["ui"]["resourceUri"], run_server.DASHBOARD_URI)
        self.assertEqual(mon_meta["com.google.antigravity/ui"]["entrypoints"][0]["type"], "global")
        self.assertEqual(mon_meta["com.google.antigravity/ui"]["entrypoints"][0]["title"], "Codex")

        stat_meta = by_name["codex_open_status"]["_meta"]
        self.assertEqual(stat_meta["ui"]["resourceUri"], run_server.SIDEBAR_URI)
        ep = stat_meta["com.google.antigravity/ui"]["entrypoints"][0]
        self.assertEqual(ep["type"], "aux_pane")
        self.assertEqual(ep["title"], "Codex")
        self.assertTrue(ep.get("hideFloatingComposer"))

        # Resources still readable
        res_dash = run_server.handle_message(None, {"method": "resources/read", "params": {"uri": run_server.DASHBOARD_URI}})  # type: ignore[arg-type]
        self.assertTrue(len(res_dash["contents"][0]["text"]) > 100)
        res_side = run_server.handle_message(None, {"method": "resources/read", "params": {"uri": run_server.SIDEBAR_URI}})  # type: ignore[arg-type]
        self.assertTrue(len(res_side["contents"][0]["text"]) > 100)

    def test_open_panel_tools_return_lightweight_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = CodexBridgeClient(data_dir=Path(td))
            c.pins.pin("thr_1", title="主线", cwd=td)
            for tool_name in ("codex_open_monitor", "codex_open_status"):
                res = run_server.handle_message(c, {"method": "tools/call", "params": {"name": tool_name, "arguments": {}}})
                self.assertNotIn("isError", res)
                sc = res["structuredContent"]
                self.assertTrue(sc["ok"])
                self.assertIn("defaults", sc)
                self.assertIn("sandbox_mode", sc["defaults"])
                self.assertIn("font_scale", sc["defaults"])
                self.assertEqual(len(sc["pins"]), 1)
                self.assertEqual(sc["pins"][0]["thread_id"], "thr_1")
                self.assertEqual(sc["active_jobs"], [])
                self.assertNotIn("history", sc)
                self.assertNotIn("stats", sc)


class TestSandboxesAndDefaults(unittest.TestCase):
    def test_default_sandbox_fallback_is_workspace_write(self) -> None:
        self.assertEqual(DEFAULT_SANDBOX_FALLBACK, "workspace-write")

    def test_all_three_sandboxes_and_network_access_policies(self) -> None:
        self.assertEqual(_build_sandbox_policy("read-only"), {"type": "readOnly", "networkAccess": True})
        self.assertEqual(
            _build_sandbox_policy("workspace-write"),
            {
                "type": "workspaceWrite",
                "writableRoots": [],
                "excludeTmpdirEnvVar": False,
                "excludeSlashTmp": False,
                "networkAccess": True,
            },
        )
        self.assertEqual(_build_sandbox_policy("danger-full-access"), {"type": "dangerFullAccess"})
        with self.assertRaises(ValueError):
            _build_sandbox_policy("invalid-mode")

    def test_turn_and_thread_start_pass_all_three_sandboxes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            c = CodexBridgeClient(data_dir=Path(td))
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            captured: list[tuple[str, dict]] = []

            def fake_request(method: str, params: dict, timeout_sec: float = 30.0) -> dict:
                captured.append((method, dict(params)))
                if method == "thread/start":
                    return {
                        "thread": {"id": f"thr_{params['sandbox']}"},
                        "model": "codex-default",
                        "reasoningEffort": "high",
                        "sandbox": {"type": params["sandbox"]},
                        "cwd": td,
                    }
                if method == "turn/start":
                    tid = params["threadId"]
                    q = c._thread_queues[tid]
                    q.put(
                        {
                            "method": "item/completed",
                            "params": {"turnId": "t1", "item": {"type": "agentMessage", "phase": "final_answer", "text": "ok"}},
                        }
                    )
                    q.put({"method": "turn/completed", "params": {"turn": {"id": "t1", "status": "completed"}}})
                    return {"turn": {"id": "t1"}}
                return {}

            c._request = fake_request  # type: ignore[method-assign]

            expected_policies = {
                "read-only": {"type": "readOnly", "networkAccess": True},
                "workspace-write": {
                    "type": "workspaceWrite",
                    "writableRoots": [],
                    "excludeTmpdirEnvVar": False,
                    "excludeSlashTmp": False,
                    "networkAccess": True,
                },
                "danger-full-access": {"type": "dangerFullAccess"},
            }
            for sb, expected_policy in expected_policies.items():
                captured.clear()
                res = c._execute_turn(prompt="ping", cwd=td, sandbox=sb)
                self.assertEqual(res["text"], "ok")
                self.assertEqual(res["sandbox"], expected_policy["type"])
                self.assertEqual(captured[0][0], "thread/start")
                self.assertEqual(captured[0][1]["sandbox"], sb)
                self.assertFalse(captured[0][1]["ephemeral"])
                self.assertEqual(captured[1][0], "turn/start")
                self.assertEqual(captured[1][1]["sandboxPolicy"], expected_policy)
                self.assertEqual(captured[1][1]["approvalPolicy"], "never")

    def test_defaults_from_config_toml_isolated_cwd_and_font_scale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            codex_home = base / ".codex"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                'model = "codex-default"\n'
                'model_reasoning_effort = "high"\n'
                'service_tier = "priority"\n'
                'sandbox_mode = "danger-full-access"\n',
                encoding="utf-8",
            )
            parsed = read_codex_defaults(codex_home)
            self.assertEqual(parsed["default_model"], "codex-default")
            self.assertEqual(parsed["default_reasoning_effort"], "high")
            self.assertEqual(parsed["service_tier"], "priority")
            self.assertEqual(parsed["sandbox_mode"], "danger-full-access")

            default_ws = base / "auto_cwd"
            data_dir = base / "data"
            c = CodexBridgeClient(data_dir=data_dir)
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            fake_codex = base / "codex"
            fake_codex.write_text("", encoding="utf-8")
            c._resolved_exe = str(fake_codex)
            c._request = lambda method, params, timeout_sec=15.0: (  # type: ignore[method-assign]
                {"data": [{"id": "thr_x", "name": "Demo", "preview": "hi", "cwd": str(base)}]}
                if method == "thread/list"
                else {"data": [{"id": "codex-default", "displayName": "Codex Default"}]}
            )

            with (
                mock.patch("bridge.client.read_codex_defaults", return_value=parsed),
                mock.patch.dict(
                    os.environ,
                    {"CODEX_BRIDGE_DEFAULT_CWD": str(default_ws), "CODEX_BRIDGE_FONT_SCALE": "1.25"},
                    clear=False,
                ),
            ):
                ml = c.list_models()
                self.assertEqual(ml["defaults"]["model"], "codex-default")
                self.assertEqual(ml["defaults"]["reasoning_effort"], "high")
                self.assertEqual(ml["defaults"]["service_tier"], "priority")
                self.assertEqual(ml["defaults"]["sandbox_mode"], "danger-full-access")
                self.assertEqual(ml["defaults"]["font_scale"], 1.25)

                dt = c.discover_codex_threads(limit=10)
                self.assertEqual(dt["defaults"]["sandbox_mode"], "danger-full-access")
                self.assertEqual(dt["defaults"]["font_scale"], 1.25)
                self.assertEqual(dt["pins"], [])
                self.assertEqual(dt["active_jobs"], [])
                self.assertFalse(dt["threads"][0]["pinned"])

                launched: list[dict] = []

                def fake_launch(**kwargs):
                    launched.append(kwargs)
                    return {
                        "job_id": "job_auto",
                        "status": "running",
                        "thread_id": kwargs.get("thread_id"),
                        "sandbox": kwargs["sandbox"],
                        "cwd": kwargs["cwd"],
                        "started_at": time.monotonic(),
                        "steps": [],
                    }, threading.Event(), object()

                c._launch_job = fake_launch  # type: ignore[method-assign]
                send_res = c.app_chat_send(prompt="测试自动目录与默认沙箱")
                self.assertTrue(default_ws.is_dir())
                self.assertEqual(send_res["cwd"], str(default_ws))
                self.assertEqual(send_res["sandbox"], "danger-full-access")
                self.assertEqual(launched[-1]["cwd"], str(default_ws))
                self.assertEqual(launched[-1]["sandbox"], "danger-full-access")

            # Fallback when sandbox_mode absent in config -> workspace-write (safe OSS default)
            empty_defaults = {
                "default_model": None,
                "default_reasoning_effort": None,
                "service_tier": None,
                "sandbox_mode": None,
                "cached_models": {},
            }
            with (
                mock.patch("bridge.client.read_codex_defaults", return_value=empty_defaults),
                mock.patch.dict(os.environ, {"CODEX_BRIDGE_DEFAULT_CWD": "", "CODEX_BRIDGE_FONT_SCALE": "9.9"}, clear=False),
            ):
                self.assertEqual(c._resolve_sandbox(None), "workspace-write")
                pub = c._public_defaults()
                self.assertEqual(pub["sandbox_mode"], "workspace-write")
                self.assertEqual(pub["font_scale"], 1.0)
                iso_cwd = Path(c._resolve_default_write_cwd())
                self.assertTrue(iso_cwd.is_dir())
                self.assertTrue(iso_cwd.resolve().is_relative_to((data_dir / "workspaces").resolve()))


class TestHandoffAndTaskStatusLoop(unittest.TestCase):
    def test_codex_task_status_wait_and_cancel_handoff_closure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            c = CodexBridgeClient(data_dir=base / "data")
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            release_turn = threading.Event()
            turn_started = threading.Event()
            interrupted: list[tuple[str, str]] = []

            def controlled_request(method: str, params: dict, timeout_sec: float = 30.0) -> dict:
                if method == "thread/start":
                    return {"thread": {"id": f"thr_{len(interrupted)}_{turn_started.is_set()}"}, "model": "codex-default", "cwd": str(base)}
                if method == "turn/start":
                    tid = params["threadId"]
                    turn_started.set()

                    def finish_later() -> None:
                        if release_turn.wait(timeout=3.0):
                            q = c._thread_queues.get(tid)
                            if q is not None:
                                q.put(
                                    {
                                        "method": "item/completed",
                                        "params": {
                                            "turnId": "t_wait",
                                            "item": {"type": "agentMessage", "phase": "final_answer", "text": "completed after handoff"},
                                        },
                                    }
                                )
                                q.put({"method": "turn/completed", "params": {"turn": {"id": "t_wait", "status": "completed"}}})

                    threading.Thread(target=finish_later, daemon=True).start()
                    return {"turn": {"id": "t_wait"}}
                if method == "turn/interrupt":
                    interrupted.append((params["threadId"], params["turnId"]))
                    q = c._thread_queues.get(params["threadId"])
                    if q is not None:
                        q.put({"method": "turn/completed", "params": {"turn": {"id": params["turnId"], "status": "interrupted"}}})
                    return {}
                return {}

            c._request = controlled_request  # type: ignore[method-assign]

            # 1) Immediate handoff via sync_wait_sec=0 returns next_action mentioning codex_task_status
            handoff_res = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {
                        "name": "codex_run_task",
                        "arguments": {"prompt": "long build", "cwd": str(base), "sandbox": "workspace-write", "sync_wait_sec": 0},
                    },
                },
            )
            self.assertNotIn("isError", handoff_res)
            sc = handoff_res["structuredContent"]
            self.assertTrue(sc["handoff"])
            self.assertIn("codex_task_status", sc["next_action"])
            job_id = sc["job_id"]
            self.assertTrue(turn_started.wait(timeout=3.0))

            # 2) action="status" reports running + next_action
            st_res = run_server.handle_message(
                c,
                {"method": "tools/call", "params": {"name": "codex_task_status", "arguments": {"job_id": job_id, "action": "status"}}},
            )
            self.assertNotIn("isError", st_res)
            self.assertEqual(st_res["structuredContent"]["status"], "running")
            self.assertIn("codex_task_status", st_res["structuredContent"]["next_action"])

            # 3) action="wait" waits for completion and returns final result
            threading.Timer(0.08, release_turn.set).start()
            wait_res = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {"name": "codex_task_status", "arguments": {"job_id": job_id, "action": "wait", "wait_sec": 5}},
                },
            )
            self.assertNotIn("isError", wait_res)
            self.assertEqual(wait_res["structuredContent"]["status"], "completed")
            self.assertEqual(wait_res["structuredContent"]["result"]["text"], "completed after handoff")

            # 4) action="cancel" interrupts a running background job
            release_turn.clear()
            turn_started.clear()
            handoff2 = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {"name": "codex_ask", "arguments": {"prompt": "slow review", "cwd": str(base), "sync_wait_sec": 0}},
                },
            )
            job2_id = handoff2["structuredContent"]["job_id"]
            self.assertTrue(turn_started.wait(timeout=3.0))
            for _ in range(30):
                if c.task_status(job2_id, wait_sec=0.0).get("turn_id"):
                    break
                time.sleep(0.02)
            cancel_res = run_server.handle_message(
                c,
                {"method": "tools/call", "params": {"name": "codex_task_status", "arguments": {"job_id": job2_id, "action": "cancel"}}},
            )
            self.assertNotIn("isError", cancel_res)
            self.assertIn(cancel_res["structuredContent"]["status"], {"cancelling", "cancelled"})
            final2 = c.task_status(job2_id, wait_sec=3.0)
            self.assertEqual(final2["status"], "cancelled")
            self.assertEqual(len(interrupted), 1)


class TestPinsAndMigration(unittest.TestCase):
    def test_pins_roundtrip_and_legacy_sessions_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            legacy_path = data_dir / "sessions.json"
            legacy_path.write_text(
                json.dumps(
                    {
                        "工程推进": {
                            "name": "工程推进",
                            "thread_id": "thr_legacy_001",
                            "cwd": "/tmp/proj",
                            "updated_at": "2026-12-28T10:00:00+01:00",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            pins_path = data_dir / "pins.json"
            store = PinStore(pins_path)
            self.assertTrue(pins_path.is_file())
            listed = store.list()
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["thread_id"], "thr_legacy_001")
            self.assertEqual(listed[0]["title"], "工程推进")
            self.assertEqual(listed[0]["cwd"], "/tmp/proj")

            c = CodexBridgeClient(data_dir=data_dir)
            pin_res = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {
                        "name": "codex_app_pins",
                        "arguments": {"action": "pin", "thread_id": "thr_new_002", "title": "新任务", "cwd": td},
                    },
                },
            )
            self.assertNotIn("isError", pin_res)
            self.assertEqual(len(pin_res["structuredContent"]["pins"]), 2)

            unpin_res = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {
                        "name": "codex_app_pins",
                        "arguments": {"action": "unpin", "thread_id": "thr_legacy_001"},
                    },
                },
            )
            self.assertTrue(unpin_res["structuredContent"]["removed"])
            self.assertEqual([p["thread_id"] for p in unpin_res["structuredContent"]["pins"]], ["thr_new_002"])


class TestNativeThreadChatAndStreaming(unittest.TestCase):
    def test_app_chat_send_poll_cancel_streaming_and_zero_legacy_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data_dir = base / "data"
            c = CodexBridgeClient(data_dir=data_dir)
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            captured: list[tuple[str, dict]] = []

            def fake_request(method: str, params: dict, timeout_sec: float = 30.0) -> dict:
                captured.append((method, dict(params)))
                if method == "thread/start":
                    return {
                        "thread": {"id": "thr_native_99"},
                        "model": params.get("model") or "codex-default",
                        "reasoningEffort": "high",
                        "serviceTier": params.get("serviceTier") or "priority",
                        "sandbox": {"type": "dangerFullAccess"},
                        "cwd": str(base),
                    }
                if method == "turn/start":
                    tid = params["threadId"]
                    q = c._thread_queues[tid]
                    q.put({"method": "item/reasoning/summaryTextDelta", "params": {"turnId": "t1", "delta": "thinking..."}})
                    q.put({"method": "item/agentMessage/delta", "params": {"turnId": "t1", "delta": "Hel"}})
                    q.put({"method": "item/agentMessage/delta", "params": {"turnId": "t1", "delta": "lo"}})
                    q.put(
                        {
                            "method": "item/completed",
                            "params": {
                                "turnId": "t1",
                                "item": {"type": "agentMessage", "phase": "final_answer", "text": "Hello"},
                            },
                        }
                    )
                    q.put({"method": "turn/completed", "params": {"turn": {"id": "t1", "status": "completed"}}})
                    return {"turn": {"id": "t1"}}
                return {}

            c._request = fake_request  # type: ignore[method-assign]

            send_res = c.app_chat_send(
                prompt="hi native",
                cwd=str(base),
                sandbox="danger-full-access",
                model="codex-default",
                reasoning_effort="high",
                service_tier="priority",
            )
            self.assertIn("job", send_res)
            self.assertEqual(send_res["cwd"], str(base))
            self.assertEqual(send_res["sandbox"], "danger-full-access")
            job_id = send_res["job"]["job_id"]

            done = c.task_status(job_id, wait_sec=5.0)
            self.assertEqual(done["status"], "completed")
            poll_res = run_server.handle_message(
                c,
                {"method": "tools/call", "params": {"name": "codex_app_chat_poll", "arguments": {"job_id": job_id}}},
            )
            job_snap = poll_res["structuredContent"]["job"]
            self.assertEqual(job_snap["thread_id"], "thr_native_99")
            self.assertEqual(job_snap["streaming_text"], "Hello")
            self.assertEqual(job_snap["thinking_text"], "thinking...")
            self.assertEqual(job_snap["result"]["text"], "Hello")
            self.assertEqual(job_snap["service_tier"], "priority")
            self.assertIsInstance(job_snap["elapsed_ms"], int)
            self.assertGreaterEqual(len(job_snap["steps"]), 1)

            self.assertFalse((data_dir / "telemetry.jsonl").exists())
            self.assertFalse((data_dir / "chats.json").exists())
            self.assertFalse((data_dir / "jobs.json").exists())

            interrupted: list[tuple[str, str]] = []
            turn_started_evt = threading.Event()

            def slow_request(method: str, params: dict, timeout_sec: float = 30.0) -> dict:
                if method == "thread/start":
                    return {"thread": {"id": "thr_cancel"}, "model": "codex-default", "cwd": str(base)}
                if method == "turn/start":
                    turn_started_evt.set()
                    return {"turn": {"id": "turn_cancel"}}
                if method == "turn/interrupt":
                    interrupted.append((params["threadId"], params["turnId"]))
                    q = c._thread_queues.get(params["threadId"])
                    if q is not None:
                        q.put({"method": "turn/completed", "params": {"turn": {"id": "turn_cancel", "status": "interrupted"}}})
                    return {}
                return {}

            c._request = slow_request  # type: ignore[method-assign]
            send2 = c.app_chat_send(prompt="long run", cwd=str(base), sandbox="read-only")
            job2_id = send2["job"]["job_id"]
            self.assertTrue(turn_started_evt.wait(timeout=3.0))
            for _ in range(30):
                if c.app_chat_poll(job_id=job2_id)["job"].get("turn_id"):
                    break
                time.sleep(0.02)
            cancel_res = run_server.handle_message(
                c,
                {"method": "tools/call", "params": {"name": "codex_app_chat_cancel", "arguments": {"job_id": job2_id}}},
            )
            self.assertNotIn("isError", cancel_res)
            self.assertIn(cancel_res["structuredContent"]["job"]["status"], {"cancelling", "cancelled"})
            final2 = c.task_status(job2_id, wait_sec=3.0)
            self.assertEqual(final2["status"], "cancelled")
            self.assertEqual(interrupted, [("thr_cancel", "turn_cancel")])


class TestMediaAndThreadReading(unittest.TestCase):
    @staticmethod
    def _make_valid_png(width: int = 4, height: int = 4, *, random_noise: bool = False) -> bytes:
        def chunk(tag: bytes, data: bytes) -> bytes:
            crc = zlib.crc32(tag + data) & 0xFFFFFFFF
            return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

        ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
        rows = bytearray()
        if random_noise:
            val = 0x12345678
            for _ in range(height):
                rows.append(0)
                for _ in range(width * 3):
                    val = (val * 1103515245 + 12345) & 0x7FFFFFFF
                    rows.append((val >> 16) & 0xFF)
        else:
            for _ in range(height):
                rows.append(0)
                rows.extend(b"\x40\x80\xc0" * width)
        idat = zlib.compress(bytes(rows), level=1 if random_noise else 6)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")

    def test_load_local_image_paths_scaling_and_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            c = CodexBridgeClient(data_dir=base / "data")

            small_png = base / "small.png"
            small_png.write_bytes(self._make_valid_png(8, 8))
            res = c.load_local_image(str(small_png))
            self.assertTrue(res["ok"])
            self.assertEqual(res["mime"], "image/png")
            self.assertFalse(res["scaled"])
            self.assertTrue(res["data_uri"].startswith("data:image/png;base64,"))

            cn_name = "测试 预览图.png"
            cn_png = base / cn_name
            cn_png.write_bytes(self._make_valid_png(6, 6))
            uri_res = c.load_local_image(cn_png.as_uri())
            self.assertTrue(uri_res["ok"], uri_res)
            self.assertEqual(uri_res["name"], cn_name)

            sub = base / "outputs"
            sub.mkdir()
            (sub / "chart.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>', encoding="utf-8")
            rel_res = c.load_local_image("outputs/chart.svg", cwd=str(base))
            self.assertTrue(rel_res["ok"])
            self.assertEqual(rel_res["mime"], "image/svg+xml")

            large_png = base / "large_noise.png"
            large_png.write_bytes(self._make_valid_png(600, 320, random_noise=True))
            self.assertGreater(large_png.stat().st_size, 300 * 1024)
            scaled_res = c.load_local_image(str(large_png), max_edge=800)
            has_host_scaler = (
                (sys.platform == "darwin" and bool(shutil.which("sips") or os.path.isfile("/usr/bin/sips")))
                or bool(shutil.which("magick"))
                or (sys.platform != "win32" and bool(shutil.which("convert")))
            )
            if has_host_scaler:
                self.assertTrue(scaled_res["ok"], scaled_res)
                self.assertTrue(scaled_res["scaled"])
                self.assertLess(scaled_res["bytes"], scaled_res["original_bytes"])
            else:
                self.assertFalse(scaled_res["ok"], scaled_res)
                self.assertIn("ImageMagick", scaled_res["error"])

            mcp_res = run_server.handle_message(
                c,
                {"method": "tools/call", "params": {"name": "codex_app_load_image", "arguments": {"path": str(small_png)}}},
            )
            self.assertNotIn("data:image/", mcp_res["content"][0]["text"])
            self.assertTrue(mcp_res["structuredContent"]["data_uri"].startswith("data:image/png;base64,"))

            txt_file = base / "secret.txt"
            txt_file.write_text("do not read", encoding="utf-8")
            for bad_path in (
                "https://example.com/a.png",
                "http://localhost/a.png",
                "data:image/png;base64,AAAA",
                str(txt_file),
                str(base / "missing.png"),
                str(base),
                "relative_without_cwd.png",
                str(small_png) + "\x00.png",
            ):
                bad_res = c.load_local_image(bad_path)
                self.assertFalse(bad_res["ok"], f"Expected rejection for {bad_path!r}")
                self.assertNotIn("data_uri", bad_res)

    def test_load_local_image_blocks_path_traversal_and_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            project_dir = base / "project"
            project_dir.mkdir()
            fake_tmp = base / "isolated_tmp"
            fake_tmp.mkdir()
            outside_dir = base / "outside_secret"
            outside_dir.mkdir()

            outside_img = outside_dir / "secret.png"
            outside_img.write_bytes(self._make_valid_png(8, 8))
            inside_img = project_dir / "allowed.png"
            inside_img.write_bytes(self._make_valid_png(8, 8))

            evil_symlink = project_dir / "escape_link.png"
            evil_symlink.symlink_to(outside_img)

            c = CodexBridgeClient(data_dir=base / "data")
            with (
                mock.patch("bridge.client.tempfile.gettempdir", return_value=str(fake_tmp)),
                mock.patch.dict(os.environ, {"CODEX_BRIDGE_DEFAULT_CWD": ""}, clear=False),
            ):
                # Inside cwd is permitted
                ok_res = c.load_local_image("allowed.png", cwd=str(project_dir))
                self.assertTrue(ok_res["ok"], ok_res)

                # Traversal ../../outside_secret/secret.png is blocked
                trav_res = c.load_local_image("../outside_secret/secret.png", cwd=str(project_dir))
                self.assertFalse(trav_res["ok"])
                self.assertEqual(trav_res["error"], "Image path is outside allowed local directories")

                # Direct absolute path outside allowed roots is blocked
                abs_res = c.load_local_image(str(outside_img), cwd=str(project_dir))
                self.assertFalse(abs_res["ok"])
                self.assertEqual(abs_res["error"], "Image path is outside allowed local directories")

                # Symlink inside cwd pointing outside allowed roots is blocked
                sym_res = c.load_local_image("escape_link.png", cwd=str(project_dir))
                self.assertFalse(sym_res["ok"])
                self.assertEqual(sym_res["error"], "Image path is outside allowed local directories")

    def test_windows_file_uri_normalization(self) -> None:
        self.assertEqual(
            _normalize_file_uri_path("file:///C:/Users/Alice/shot%201.png", is_windows=True),
            "C:/Users/Alice/shot 1.png",
        )
        self.assertEqual(
            _normalize_file_uri_path("file://localhost/D:/work/img.png", is_windows=True),
            "D:/work/img.png",
        )
        self.assertEqual(
            _normalize_file_uri_path("file:///tmp/shot.png", is_windows=False),
            "/tmp/shot.png",
        )

    def test_non_macos_image_scaler_fallback_error_message(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            c = CodexBridgeClient(data_dir=base / "data")
            huge_png = base / "huge.png"
            huge_png.write_bytes(self._make_valid_png(700, 420, random_noise=True))
            self.assertGreater(huge_png.stat().st_size, 550 * 1024)

            with (
                mock.patch("bridge.client.sys.platform", "linux"),
                mock.patch("bridge.client.shutil.which", return_value=None),
            ):
                res = c.load_local_image(str(huge_png))
                self.assertFalse(res["ok"])
                self.assertIn("ImageMagick", res["error"])

    def test_read_codex_thread_media_tables_context_and_pagination(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            rollout = base / "rollout-sample.jsonl"
            rollout.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "event_msg",
                                "payload": {
                                    "type": "thread_settings_applied",
                                    "thread_settings": {"model": "codex-mini", "service_tier": "priority", "reasoning_effort": "high"},
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "type": "event_msg",
                                "payload": {
                                    "type": "token_count",
                                    "info": {
                                        "last_token_usage": {
                                            "input_tokens": 120000,
                                            "cached_input_tokens": 90000,
                                            "output_tokens": 500,
                                            "reasoning_output_tokens": 100,
                                            "total_tokens": 120500,
                                        },
                                        "model_context_window": 475000,
                                    },
                                },
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            md_body = (
                "## 调研结果\n\n"
                "| 页面 | 动作 |\n|---|---|\n| 庭院 | 收割三叶草 |\n\n"
                "参考：[官方页面](https://example.com/frog)\n\n"
                "![实机画面](outputs/frog.png)\n"
                "![音频非图片](outputs/voice.wav)\n"
                "![外链图](https://example.com/pic.jpg)\n"
            )
            fake_turns = [
                {
                    "id": "turn_0",
                    "startedAt": 1700000000,
                    "completedAt": 1700000005,
                    "durationMs": 5000,
                    "items": [
                        {"type": "userMessage", "content": [{"type": "text", "text": "第一轮"}]},
                        {"type": "agentMessage", "phase": "final_answer", "text": "第一轮回复"},
                    ],
                },
                {
                    "id": "turn_1",
                    "startedAt": 1700000100,
                    "completedAt": 1700000112,
                    "durationMs": 12000,
                    "items": [
                        {
                            "type": "userMessage",
                            "content": [
                                {"type": "text", "text": "请看这张截图"},
                                {"type": "localImage", "path": "/tmp/user_shot.png"},
                            ],
                        },
                        {"type": "reasoning", "summary": ["先分析表格和图片"]},
                        {"type": "commandExecution", "command": "ls -la", "exitCode": 0, "durationMs": 80, "status": "completed"},
                        {
                            "type": "imageGeneration",
                            "savedPath": "/tmp/generated_icon.png",
                            "revisedPrompt": "clean macOS icon",
                            "status": "completed",
                        },
                        {
                            "type": "agentMessage",
                            "phase": "final_answer",
                            "text": md_body,
                            "memoryCitation": {
                                "entries": [{"path": "notes.md", "lineStart": 10, "lineEnd": 20, "note": "记忆引用"}],
                                "threadIds": ["thr_prev"],
                            },
                        },
                    ],
                },
            ]

            c = CodexBridgeClient(data_dir=base / "data")
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            c._request = lambda method, params, timeout_sec=15.0: {  # type: ignore[method-assign]
                "thread": {
                    "id": "thr_rich",
                    "name": "测试图文线程",
                    "preview": "第一轮",
                    "cwd": str(base),
                    "model": "codex-mini",
                    "reasoningEffort": "high",
                    "path": str(rollout),
                    "turns": fake_turns,
                }
            }

            p1 = c.read_codex_thread("thr_rich", max_turns=1)
            self.assertEqual(p1["total_turns"], 2)
            self.assertEqual(p1["returned_turns"], 1)
            self.assertTrue(p1["has_more"])
            self.assertEqual(p1["service_tier"], "priority")
            self.assertEqual(p1["context_tokens"], 120500)
            self.assertFalse(p1["context_tokens_estimated"])
            self.assertEqual(p1["context_window"], 475000)

            u_msg, a_msg = p1["messages"]
            self.assertEqual(u_msg["images"][0]["path"], "/tmp/user_shot.png")
            self.assertIn("| 页面 | 动作 |", a_msg["text"])
            img_paths = [img.get("path") or img.get("url") for img in a_msg["images"]]
            self.assertIn(str((base / "outputs/frog.png").resolve(strict=False)), img_paths)
            self.assertIn("https://example.com/pic.jpg", img_paths)
            self.assertIn("/tmp/generated_icon.png", img_paths)
            self.assertFalse(any("voice.wav" in str(p) for p in img_paths))
            self.assertEqual(a_msg["citations"][0]["path"], "notes.md")

            p2 = c.read_codex_thread("thr_rich", max_turns=10, before_turn=p1["start_turn_index"])
            self.assertFalse(p2["has_more"])
            self.assertEqual(p2["messages"][0]["text"], "第一轮")

    def test_read_codex_thread_scheduled_automation_turns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            c = CodexBridgeClient(data_dir=base / "data")
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            c._request = lambda method, params, timeout_sec=15.0: {  # type: ignore[method-assign]
                "thread": {
                    "id": "thr_sched",
                    "name": "定时任务测试",
                    "cwd": str(base),
                    "model": "codex-default",
                    "turns": [
                        {
                            "id": "turn_sched_1",
                            "startedAt": None,
                            "completedAt": 1798057693,
                            "durationMs": 84000,
                            "items": [
                                {
                                    "type": "functionCallOutput",
                                    "name": "automation_run",
                                    "kind": "automation",
                                    "output": (
                                        "<heartbeat>\n"
                                        "  <automation_id>abc-123</automation_id>\n"
                                        "  <current_time_iso>2026-12-23T20:26:49.099Z</current_time_iso>\n"
                                        "  <instructions>\n每日检查量化收益与仓位。\n  </instructions>\n"
                                        "</heartbeat>"
                                    ),
                                },
                                {"type": "agentMessage", "phase": "final_answer", "text": "今日无异常"},
                            ],
                        }
                    ],
                }
            }
            res = c.read_codex_thread("thr_sched", max_turns=10)
            u1, a1 = res["messages"]
            self.assertTrue(u1["is_scheduled"])
            self.assertEqual(u1["text"], "每日检查量化收益与仓位。")
            self.assertEqual(u1["started_at"], 1798057609)
            self.assertNotIn("functionCallOutput", [s["kind"] for s in a1["steps"]])

    def test_models_context_window_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            codex_home = Path(td)
            (codex_home / "models_cache.json").write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "slug": "codex-default",
                                "context_window": 272000,
                                "effective_context_window_percent": 95,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            defaults = read_codex_defaults(codex_home)
            self.assertEqual(resolve_model_context_window("codex-default", defaults), (258400, 272000))


class TestGhostTextSuggestReply(unittest.TestCase):
    def test_pick_suggest_model_uses_generic_lightweight_keywords(self) -> None:
        defaults = {
            "default_model": "codex-pro",
            "cached_models": {
                "codex-pro": {"supported_reasoning_levels": ["medium", "high"]},
                "codex-mini": {"supported_reasoning_levels": ["low", "medium"]},
            },
        }
        chosen, effort, _ = _pick_suggest_model(defaults)
        self.assertEqual(chosen, "codex-mini")
        self.assertEqual(effort, "low")

    def test_native_prediction_ambient_isolation_and_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj_dir = base / "myproj"
            proj_dir.mkdir()
            ambient_dir = base / "ambient"
            hash_dir = ambient_dir / "abcd1234"
            hash_dir.mkdir(parents=True)
            now_ms = int(time.time() * 1000)
            (hash_dir / "ambient-suggestions.json").write_text(
                json.dumps(
                    {
                        "projectRoot": str(proj_dir),
                        "generatedAtMs": now_ms,
                        "currentSuggestionIds": ["s1"],
                        "suggestions": [
                            {"id": "s1", "title": "补充单元测试并运行验证", "status": "pending", "updatedAtMs": now_ms}
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            c = CodexBridgeClient(data_dir=base / "data")
            c._ambient_suggestions_dir = ambient_dir
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            c._request = lambda method, params, timeout_sec=15.0: {  # type: ignore[method-assign]
                "thread": {
                    "id": "thr_amb",
                    "name": "测试会话",
                    "cwd": str(proj_dir),
                    "model": "codex-default",
                    "turns": [
                        {
                            "id": "turn_1",
                            "startedAt": (now_ms // 1000) - 10,
                            "completedAt": (now_ms // 1000) - 2,
                            "items": [
                                {"type": "userMessage", "content": [{"type": "text", "text": "写完接口了吗"}]},
                                {"type": "agentMessage", "phase": "final_answer", "text": "已经实现完了。"},
                            ],
                        }
                    ],
                }
            }

            tr = c.read_codex_thread("thr_amb", max_turns=5)
            self.assertEqual(tr["initial_suggestion"], "")

            c._handle_native_prediction_notification(
                {
                    "threadId": "thr_amb",
                    "sourceTurnId": "turn_1",
                    "result": {"type": "completed", "text": "“帮我跑一下全量回归测试并顺便检查边界条件”"},
                }
            )
            tr2 = c.read_codex_thread("thr_amb", max_turns=5)
            self.assertEqual(tr2["initial_suggestion"], "帮我跑一下全量回归测试并顺便检查边界条件")
            self.assertEqual(tr2["initial_suggestion_source"], "native")

            s_pred = c.suggest_reply(thread_id="thr_amb", cwd=str(proj_dir), last_assistant_text="已经实现完了。")
            self.assertTrue(s_pred["ok"])
            self.assertEqual(s_pred["source"], "native")

            long_cjk = "请帮我把这两个接口的边界用例全部补齐，并跑完双仓单元测试确认没有遗漏任何异常分支，然后再检查一遍文档和注释。"
            self.assertTrue(40 < len(_sanitize_suggestion(long_cjk)) <= 55)

    def test_ephemeral_generation_cache_force_and_silent_degradation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data_dir = base / "data"
            c = CodexBridgeClient(data_dir=data_dir)
            c._ambient_suggestions_dir = base / "empty_ambient"
            c.ensure_started = lambda: None  # type: ignore[method-assign]
            calls: list[tuple[str, dict]] = []
            turn_counter = [0]

            def fake_request(method: str, params: dict, timeout_sec: float = 15.0) -> dict:
                calls.append((method, dict(params)))
                if method == "thread/start":
                    return {"thread": {"id": f"thr_eph_{turn_counter[0]}"}, "model": params.get("model") or "codex-mini"}
                if method == "turn/start":
                    turn_counter[0] += 1
                    tid = params["threadId"]
                    q = c._thread_queues[tid]
                    reply = '用户: "那帮我给 _pending 加上超时清理兜底吧。"\n补充' if turn_counter[0] == 1 else "把这段改成并发安全并补个单测。"
                    q.put({"method": "item/completed", "params": {"turnId": f"t_{turn_counter[0]}", "item": {"type": "agentMessage", "phase": "final_answer", "text": reply}}})
                    q.put({"method": "turn/completed", "params": {"turn": {"id": f"t_{turn_counter[0]}", "status": "completed"}}})
                    return {"turn": {"id": f"t_{turn_counter[0]}"}}
                return {}

            c._request = fake_request  # type: ignore[method-assign]

            acquired = [c._job_slots.acquire(blocking=False) for _ in range(16)]
            self.assertTrue(all(acquired))
            try:
                res1 = c.suggest_reply(
                    thread_id="thr_user_main",
                    last_user_text="帮我检查 run_server.py 有没有泄漏",
                    last_assistant_text="发现 _pending 字典在长连接场景下可以加超时清理兜底。",
                )
            finally:
                for _ in range(16):
                    c._job_slots.release()

            self.assertTrue(res1["ok"])
            self.assertEqual(res1["source"], "ephemeral")
            self.assertEqual(res1["suggestion"], "那帮我给 _pending 加上超时清理兜底吧。")
            start_calls = [p for m, p in calls if m == "thread/start"]
            self.assertTrue(start_calls[0]["ephemeral"])
            self.assertEqual(start_calls[0]["config"]["mcp_servers"], {})
            self.assertEqual(list(data_dir.rglob("*")), [])

            calls_before = len(calls)
            res2 = c.suggest_reply(
                thread_id="thr_user_main",
                last_user_text="帮我检查 run_server.py 有没有泄漏",
                last_assistant_text="发现 _pending 字典在长连接场景下可以加超时清理兜底。",
            )
            self.assertEqual(res2["source"], "cache")
            self.assertTrue(res2["cached"])
            self.assertEqual(len(calls), calls_before)

            res3 = c.suggest_reply(
                thread_id="thr_user_main",
                last_user_text="帮我检查 run_server.py 有没有泄漏",
                last_assistant_text="发现 _pending 字典在长连接场景下可以加超时清理兜底。",
                force=True,
            )
            self.assertEqual(res3["source"], "ephemeral")
            self.assertEqual(res3["suggestion"], "把这段改成并发安全并补个单测。")

            self.assertFalse(c.suggest_reply()["ok"])
            c.ensure_started = mock.Mock(side_effect=RuntimeError("boom"))  # type: ignore[method-assign]
            mcp_res = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {"name": "codex_app_suggest_reply", "arguments": {"thread_id": "thr_err", "last_assistant_text": "hello"}},
                },
            )
            self.assertNotIn("isError", mcp_res)
            self.assertFalse(mcp_res["structuredContent"]["ok"])


@unittest.skipUnless((ROOT / "install.py").is_file(), "install.py not present in plugin layout")
class TestInstaller(unittest.TestCase):
    def test_install_preserves_existing_servers_and_uninstalls_cleanly(self) -> None:
        install = _load_install_module()
        assert install is not None
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config" / "mcp_config.json"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(
                json.dumps({"mcpServers": {"other-tool": {"command": "node", "args": ["a.js"]}}}),
                encoding="utf-8",
            )

            res = install.install_to_config(cfg, auto_release=False)
            self.assertTrue(Path(res["backup_path"]).is_file())
            data = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertIn("other-tool", data["mcpServers"])
            self.assertIn("local-codex", data["mcpServers"])
            self.assertEqual(data["mcpServers"]["local-codex"]["env"]["CODEX_BRIDGE_AUTO_RELEASE"], "0")

            un = install.uninstall_from_config(cfg)
            self.assertTrue(un["removed"])
            after = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertIn("other-tool", after["mcpServers"])
            self.assertNotIn("local-codex", after["mcpServers"])

    def test_dry_run_does_not_write_file(self) -> None:
        install = _load_install_module()
        assert install is not None
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "mcp_config.json"
            res = install.install_to_config(cfg, dry_run=True)
            self.assertTrue(res["dry_run"])
            self.assertFalse(cfg.exists())


if __name__ == "__main__":
    unittest.main()
