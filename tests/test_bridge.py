from __future__ import annotations

import ast
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from _bootstrap import ROOT
from bridge.client import (
    DEFAULT_SANDBOX_FALLBACK,
    CodexBridgeClient,
    _build_sandbox_policy,
)
from bridge.discovery import find_codex_exe, read_codex_defaults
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
        self.assertEqual(srv["command"], "sh")
        self.assertNotIn("${PLUGIN_ROOT}", srv["command"])
        self.assertEqual(srv["args"], ["${PLUGIN_ROOT}/bin/codex-bridge-server"])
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

            app_bundle_bin = "/Applications/Codex.app/Contents/Resources/codex"
            with (
                mock.patch.dict(os.environ, {"CODEX_BIN": ""}, clear=False),
                mock.patch("bridge.discovery.sys.platform", "darwin"),
                mock.patch("bridge.discovery.shutil.which", return_value=None),
                mock.patch("bridge.discovery.Path.home", return_value=fake_home / "empty_home"),
                mock.patch("bridge.discovery.os.path.isfile", side_effect=lambda p: p == app_bundle_bin),
            ):
                self.assertEqual(find_codex_exe(), os.path.normpath(app_bundle_bin))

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
        res_tools = run_server.handle_message(None, {"method": "tools/list"})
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

        self.assertTrue(by_name["codex_run_task"]["annotations"]["destructiveHint"])

        ts_props = by_name["codex_task_status"]["inputSchema"]["properties"]
        self.assertEqual(ts_props["action"]["enum"], ["status", "wait", "cancel"])
        self.assertEqual(ts_props["wait_sec"]["minimum"], 5)
        self.assertEqual(ts_props["wait_sec"]["maximum"], run_server.MAX_SAFE_WAIT_SEC)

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

        res_dash = run_server.handle_message(None, {"method": "resources/read", "params": {"uri": run_server.DASHBOARD_URI}})
        self.assertTrue(len(res_dash["contents"][0]["text"]) > 100)
        res_side = run_server.handle_message(None, {"method": "resources/read", "params": {"uri": run_server.SIDEBAR_URI}})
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
            c.ensure_started = lambda: None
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

            c._request = fake_request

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
            c.ensure_started = lambda: None
            fake_codex = base / "codex"
            fake_codex.write_text("", encoding="utf-8")
            c._resolved_exe = str(fake_codex)
            c._request = lambda method, params, timeout_sec=15.0: (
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

                c._launch_job = fake_launch
                send_res = c.app_chat_send(prompt="测试自动目录与默认沙箱")
                self.assertTrue(default_ws.is_dir())
                self.assertEqual(send_res["cwd"], str(default_ws))
                self.assertEqual(send_res["sandbox"], "danger-full-access")
                self.assertEqual(launched[-1]["cwd"], str(default_ws))
                self.assertEqual(launched[-1]["sandbox"], "danger-full-access")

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
