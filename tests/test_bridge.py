"""Unit and security-boundary tests for the local Antigravity-Codex Bridge."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge.sessions import SessionRegistry
from bridge.telemetry import TelemetryStore
import install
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


class TestSecurityBoundaries(unittest.TestCase):
    def test_no_network_imports_in_python_source(self) -> None:
        py_files = [ROOT / "run_server.py", ROOT / "install.py", *(ROOT / "bridge").glob("*.py")]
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


class TestSessionRegistryAndTelemetry(unittest.TestCase):
    def test_named_session_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            reg_path = Path(td) / "sessions.json"
            reg = SessionRegistry(reg_path)
            reg.bind("工程推进", "thr_main_001", cwd=r"D:\Workspace", role="主线迭代")
            reg.record_turn("工程推进", "thr_main_001", model="gpt-5-codex", reasoning_effort="high")

            reloaded = SessionRegistry(reg_path)
            self.assertEqual(reloaded.resolve_thread_id("工程推进"), "thr_main_001")
            entry = reloaded.get("工程推进")
            self.assertIsNotNone(entry)
            assert entry is not None
            self.assertEqual(entry["turn_count"], 1)
            self.assertTrue(reloaded.remove("工程推进"))
            self.assertIsNone(reloaded.resolve_thread_id("工程推进"))

    def test_telemetry_local_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = TelemetryStore(Path(td) / "telemetry.jsonl")
            cid = store.start_call(
                tool="codex_run_task",
                model="gpt-5-codex",
                reasoning_effort="medium",
                sandbox="workspace-write",
                cwd=td,
                prompt="测试任务",
                session_name="工程推进",
            )
            store.record_step(cid, "fileChange", "修改文件")
            store.finish_call(cid, status="completed", duration_ms=1200, token_usage={"total_tokens": 500})
            snap = store.get_snapshot()
            self.assertEqual(snap["stats"]["total_calls"], 1)
            self.assertEqual(snap["stats"]["total_tokens"], 500)
            self.assertEqual(snap["history"][0]["session_name"], "工程推进")

    def test_mcp_protocol_lists(self) -> None:
        res_tools = run_server.handle_message(None, {"method": "tools/list"})  # type: ignore[arg-type]
        names = {t["name"] for t in res_tools["tools"]}
        self.assertIn("codex_run_task", names)
        self.assertIn("codex_manage_sessions", names)
        self.assertIn("codex_discover_threads", names)
        self.assertIn("codex_open_monitor", names)
        self.assertIn("codex_open_status", names)

        res_html = run_server.handle_message(None, {"method": "resources/read", "params": {"uri": run_server.DASHBOARD_URI}})  # type: ignore[arg-type]
        self.assertIn("Codex 控制台", res_html["contents"][0]["text"])

    def test_auto_release_flag_defaults_on_and_releases_when_idle(self) -> None:
        from bridge.client import CodexBridgeClient
        with tempfile.TemporaryDirectory() as td:
            c = CodexBridgeClient(data_dir=Path(td))
            self.assertTrue(c.auto_release)
            self.assertFalse(c._release_if_idle())  # no proc running -> False safely


class TestInstaller(unittest.TestCase):
    def test_install_preserves_existing_servers_and_uninstalls_cleanly(self) -> None:
        import json
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config" / "mcp_config.json"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(
                json.dumps({"mcpServers": {"other-tool": {"command": "node", "args": ["a.js"]}}}),
                encoding="utf-8",
            )

            res = install.install_to_config(cfg, log_content=False)
            self.assertTrue(Path(res["backup_path"]).is_file())
            data = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertIn("other-tool", data["mcpServers"])
            self.assertIn("local-codex", data["mcpServers"])
            self.assertEqual(data["mcpServers"]["local-codex"]["env"]["CODEX_BRIDGE_LOG_CONTENT"], "0")

            un = install.uninstall_from_config(cfg)
            self.assertTrue(un["removed"])
            after = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertIn("other-tool", after["mcpServers"])
            self.assertNotIn("local-codex", after["mcpServers"])

    def test_dry_run_does_not_write_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "mcp_config.json"
            res = install.install_to_config(cfg, dry_run=True)
            self.assertTrue(res["dry_run"])
            self.assertFalse(cfg.exists())


class TestPrivacyAndSandboxFixes(unittest.TestCase):
    def test_log_content_zero_redacts_jobs_json_and_telemetry(self) -> None:
        from bridge.client import CodexBridgeClient

        secret_reply = "TOP_SECRET_CODEX_REPLY_987654"
        secret_diff = "secret_file.py | 42 +++++++"
        secret_step = "SENSITIVE_AGENT_MESSAGE_PREVIEW"

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"CODEX_BRIDGE_LOG_CONTENT": "0"}):
            c = CodexBridgeClient(data_dir=Path(td))
            self.assertFalse(c.telemetry.include_content)

            cid = c.telemetry.start_call(
                tool="codex_run_task",
                model="gpt-5-codex",
                reasoning_effort="high",
                sandbox="workspace-write",
                cwd=td,
                prompt="TOP_SECRET_PROMPT_123456",
                session_name="保密会话",
            )
            c.telemetry.record_step(cid, "agentMessage", secret_step)

            job_id = "job1234567"
            job = {
                "job_id": job_id,
                "call_id": cid,
                "tool": "codex_run_task",
                "status": "running",
                "cwd": td,
                "sandbox": "workspace-write",
                "model": "gpt-5-codex",
                "reasoning_effort": "high",
                "thread_id": "thr_1",
                "session_name": "保密会话",
                "turn_id": "turn_1",
                "started_at": time.monotonic(),
                "progress_note": secret_step,
                "steps": [{"ts": "2026-12-25T10:00:00+08:00", "kind": "agentMessage", "label": secret_step}],
                "result": None,
                "error": None,
            }
            result = {
                "status": "completed",
                "thread_id": "thr_1",
                "turn_id": "turn_1",
                "model": "gpt-5-codex",
                "reasoning_effort": "high",
                "sandbox": "workspaceWrite",
                "cwd": td,
                "duration_ms": 1234,
                "token_usage": {"total_tokens": 321},
                "text": secret_reply,
                "is_git_repo": True,
                "changed_files": [{"path": "src/app.py", "status": "M"}],
                "diff_stat": secret_diff,
            }
            with c._state_lock:
                c._jobs[job_id] = job
                c._job_events[job_id] = threading.Event()
                payload = c._finish_job_locked(job, "completed", result=result)
            assert payload is not None
            c.telemetry.finish_call(**payload)

            # In-memory result must remain intact for live tool caller
            self.assertEqual(job["result"]["text"], secret_reply)

            # Persisted jobs.json must strip all sensitive content while keeping metadata
            jobs_raw = (Path(td) / "jobs.json").read_text(encoding="utf-8")
            self.assertNotIn(secret_reply, jobs_raw)
            self.assertNotIn(secret_diff, jobs_raw)
            self.assertNotIn(secret_step, jobs_raw)
            persisted = json.loads(jobs_raw)
            self.assertEqual(len(persisted), 1)
            self.assertEqual(persisted[0]["progress_note"], "")
            self.assertEqual(persisted[0]["steps"][0]["label"], "agentMessage")
            self.assertNotIn("text", persisted[0]["result"])
            self.assertNotIn("diff_stat", persisted[0]["result"])
            self.assertEqual(persisted[0]["result"]["token_usage"]["total_tokens"], 321)
            self.assertEqual(persisted[0]["result"]["changed_files"], [{"path": "src/app.py", "status": "M"}])

            # Persisted telemetry.jsonl must also omit prompt/reply/diff_stat
            tel_raw = (Path(td) / "telemetry.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("TOP_SECRET_PROMPT_123456", tel_raw)
            self.assertNotIn(secret_reply, tel_raw)
            self.assertNotIn(secret_diff, tel_raw)
            self.assertNotIn(secret_step, tel_raw)

    def test_first_turn_always_sends_explicit_sandbox_policy(self) -> None:
        from bridge.client import CodexBridgeClient

        with tempfile.TemporaryDirectory() as td:
            c = CodexBridgeClient(data_dir=Path(td))
            captured: list[tuple[str, dict]] = []

            def fake_request(method: str, params: dict, timeout_sec: float = 30.0) -> dict:
                captured.append((method, dict(params)))
                if method == "turn/start":
                    tid = params["threadId"]
                    q = c._thread_queues[tid]
                    q.put({
                        "method": "item/completed",
                        "params": {
                            "turnId": "turn_first",
                            "item": {"type": "agentMessage", "phase": "final_answer", "text": "done"},
                        },
                    })
                    q.put({
                        "method": "turn/completed",
                        "params": {"turn": {"id": "turn_first", "status": "completed"}},
                    })
                    return {"turn": {"id": "turn_first"}}
                return {}

            c._request = fake_request  # type: ignore[method-assign]

            # Brand-new thread (thread_id=None) where cwd and sandbox already match meta
            meta = {"thread_id": "thr_new", "cwd": td, "sandbox": "workspaceWrite", "model": "gpt-5-codex", "reasoning_effort": "medium"}
            res = c._run_turn(
                "thr_new", meta, "edit file", td, "workspace-write", None, None, 30.0, time.monotonic(), None, None, thread_id=None
            )
            self.assertEqual(res["text"], "done")
            self.assertEqual(len(captured), 1)
            method, params = captured[0]
            self.assertEqual(method, "turn/start")
            self.assertEqual(params["cwd"], td)
            self.assertEqual(params["approvalPolicy"], "never")
            self.assertEqual(params["sandboxPolicy"]["type"], "workspaceWrite")
            self.assertFalse(params["sandboxPolicy"]["networkAccess"])

            # Also check read-only first turn
            captured.clear()
            meta_ro = {"thread_id": "thr_ro", "cwd": td, "sandbox": "readOnly", "model": "gpt-5-codex", "reasoning_effort": "low"}
            c._run_turn(
                "thr_ro", meta_ro, "read file", td, "read-only", None, None, 30.0, time.monotonic(), None, None, thread_id=None
            )
            self.assertEqual(captured[0][1]["sandboxPolicy"], {"type": "readOnly", "networkAccess": False})

    def test_allowed_roots_enforced_for_write_tasks(self) -> None:
        from bridge.client import CodexBridgeClient, _validate_write_cwd

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            allowed = base / "allowed"
            subproj = allowed / "subproj"
            evil_prefix = base / "allowed_evil"
            outside = base / "outside"
            for d in (allowed, subproj, evil_prefix, outside):
                d.mkdir(parents=True, exist_ok=True)

            c = CodexBridgeClient(data_dir=base / "data")
            with mock.patch.dict(os.environ, {"CODEX_BRIDGE_ALLOWED_ROOTS": str(allowed)}):
                # Inside allowed root succeeds
                _validate_write_cwd(str(allowed))
                _validate_write_cwd(str(subproj))

                # Outside and prefix-collision paths are rejected for both run_task and start_task
                with self.assertRaises(ValueError) as ctx1:
                    c.run_task(prompt="hello", cwd=str(outside))
                self.assertIn("CODEX_BRIDGE_ALLOWED_ROOTS", str(ctx1.exception))

                with self.assertRaises(ValueError) as ctx2:
                    c.start_task(prompt="hello", cwd=str(evil_prefix))
                self.assertIn("CODEX_BRIDGE_ALLOWED_ROOTS", str(ctx2.exception))

            # Unset env var preserves default unrestricted behavior
            with mock.patch.dict(os.environ, {"CODEX_BRIDGE_ALLOWED_ROOTS": ""}):
                _validate_write_cwd(str(outside))


if __name__ == "__main__":
    unittest.main()
