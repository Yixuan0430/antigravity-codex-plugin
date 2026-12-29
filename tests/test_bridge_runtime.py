from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

import _bootstrap
from bridge.client import (
    CodexBridgeClient,
    _pick_suggest_model,
    _sanitize_suggestion,
)
from bridge.sessions import PinStore
import run_server

assert _bootstrap.ROOT.is_dir()


class TestHandoffAndTaskStatusLoop(unittest.TestCase):
    def test_codex_task_status_wait_and_cancel_handoff_closure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            c = CodexBridgeClient(data_dir=base / "data")
            c.ensure_started = lambda: None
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

            c._request = controlled_request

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

            st_res = run_server.handle_message(
                c,
                {"method": "tools/call", "params": {"name": "codex_task_status", "arguments": {"job_id": job_id, "action": "status"}}},
            )
            self.assertNotIn("isError", st_res)
            self.assertEqual(st_res["structuredContent"]["status"], "running")
            self.assertIn("codex_task_status", st_res["structuredContent"]["next_action"])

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
            c.ensure_started = lambda: None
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

            c._request = fake_request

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

            c._request = slow_request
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
            c.ensure_started = lambda: None
            c._request = lambda method, params, timeout_sec=15.0: {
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
            c.ensure_started = lambda: None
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

            c._request = fake_request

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
            c.ensure_started = mock.Mock(side_effect=RuntimeError("boom"))
            mcp_res = run_server.handle_message(
                c,
                {
                    "method": "tools/call",
                    "params": {"name": "codex_app_suggest_reply", "arguments": {"thread_id": "thr_err", "last_assistant_text": "hello"}},
                },
            )
            self.assertNotIn("isError", mcp_res)
            self.assertFalse(mcp_res["structuredContent"]["ok"])


if __name__ == "__main__":
    unittest.main()
