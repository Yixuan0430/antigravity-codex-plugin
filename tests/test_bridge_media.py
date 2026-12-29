from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib

import _bootstrap
from bridge.client import CodexBridgeClient, _normalize_file_uri_path
from bridge.discovery import read_codex_defaults, resolve_model_context_window
import run_server

assert _bootstrap.ROOT.is_dir()


def _write_sample_rollout(base: Path) -> Path:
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
    return rollout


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
                ok_res = c.load_local_image("allowed.png", cwd=str(project_dir))
                self.assertTrue(ok_res["ok"], ok_res)

                trav_res = c.load_local_image("../outside_secret/secret.png", cwd=str(project_dir))
                self.assertFalse(trav_res["ok"])
                self.assertEqual(trav_res["error"], "Image path is outside allowed local directories")

                abs_res = c.load_local_image(str(outside_img), cwd=str(project_dir))
                self.assertFalse(abs_res["ok"])
                self.assertEqual(abs_res["error"], "Image path is outside allowed local directories")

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
            rollout = _write_sample_rollout(base)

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
            c.ensure_started = lambda: None
            c._request = lambda method, params, timeout_sec=15.0: {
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
            c.ensure_started = lambda: None
            c._request = lambda method, params, timeout_sec=15.0: {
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


if __name__ == "__main__":
    unittest.main()
