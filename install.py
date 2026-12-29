"""Zero-dependency one-click installer for Antigravity MCP (`~/.gemini/config/mcp_config.json`).

Security guarantees:
- Pure Python 3.11+ standard library, zero network imports.
- Only touches the target `mcp_config.json` (with automatic `.bak` backup).
- Preserves all existing MCP servers and unrelated config keys.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any


SERVER_NAME_DEFAULT = "local-codex"
DEFAULT_CONFIG_PATH = Path.home() / ".gemini" / "config" / "mcp_config.json"
REPO_ROOT = Path(__file__).resolve().parent
SERVER_SCRIPT = REPO_ROOT / "run_server.py"


def build_server_entry(
    *,
    python_exe: str | None = None,
    server_script: Path | None = None,
    auto_release: bool = True,
) -> dict[str, Any]:
    return {
        "command": python_exe or sys.executable,
        "args": [str((server_script or SERVER_SCRIPT).resolve())],
        "env": {
            "CODEX_BRIDGE_AUTO_RELEASE": "1" if auto_release else "0",
        },
    }


def load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.is_file():
        return {"mcpServers": {}}
    raw = config_path.read_text(encoding="utf-8").strip()
    if not raw:
        return {"mcpServers": {}}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {config_path}")
    return data


def save_config_atomic(config_path: Path, data: dict[str, Any], *, make_backup: bool = True) -> Path | None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    if make_backup and config_path.is_file():
        backup_path = config_path.with_name(config_path.name + ".bak")
        shutil.copy2(config_path, backup_path)
    tmp_path = config_path.with_name(config_path.name + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(config_path)
    return backup_path


def install_to_config(
    config_path: Path,
    *,
    server_name: str = SERVER_NAME_DEFAULT,
    python_exe: str | None = None,
    server_script: Path | None = None,
    auto_release: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    data = load_config(config_path)
    servers = data.get("mcpServers")
    if servers is None:
        servers = {}
        data["mcpServers"] = servers
    if not isinstance(servers, dict):
        raise ValueError(f"'mcpServers' in {config_path} must be a JSON object.")

    entry = build_server_entry(
        python_exe=python_exe,
        server_script=server_script,
        auto_release=auto_release,
    )
    servers[server_name] = entry

    backup_path: Path | None = None
    if not dry_run:
        backup_path = save_config_atomic(config_path, data)

    return {
        "action": "install",
        "config_path": str(config_path),
        "backup_path": str(backup_path) if backup_path else None,
        "server_name": server_name,
        "entry": entry,
        "dry_run": dry_run,
    }


def uninstall_from_config(
    config_path: Path,
    *,
    server_name: str = SERVER_NAME_DEFAULT,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not config_path.is_file():
        return {
            "action": "uninstall",
            "config_path": str(config_path),
            "server_name": server_name,
            "removed": False,
            "dry_run": dry_run,
        }
    data = load_config(config_path)
    servers = data.get("mcpServers")
    removed = isinstance(servers, dict) and (servers.pop(server_name, None) is not None)
    backup_path: Path | None = None
    if removed and not dry_run:
        backup_path = save_config_atomic(config_path, data)
    return {
        "action": "uninstall",
        "config_path": str(config_path),
        "backup_path": str(backup_path) if backup_path else None,
        "server_name": server_name,
        "removed": removed,
        "dry_run": dry_run,
    }


def run_doctor(python_exe: str, server_script: Path) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [python_exe, str(server_script), "--doctor"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    output = (proc.stdout or proc.stderr or "").strip()
    return proc.returncode == 0, output


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    if sys.version_info < (3, 11):
        print("[ERROR] Python 3.11+ is required (found " + sys.version.split()[0] + ")", file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(
        description="Register Antigravity Codex Plugin MCP server in Antigravity global config."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to Antigravity mcp_config.json (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--name",
        default=SERVER_NAME_DEFAULT,
        help=f"Entry name under mcpServers (default: {SERVER_NAME_DEFAULT})",
    )
    parser.add_argument(
        "--no-auto-release",
        action="store_true",
        help="Set CODEX_BRIDGE_AUTO_RELEASE=0 to keep the underlying app-server warm while idle.",
    )
    parser.add_argument("--uninstall", action="store_true", help="Remove this server entry from Antigravity config.")
    parser.add_argument("--dry-run", action="store_true", help="Preview the config entry without modifying any files.")
    parser.add_argument("--skip-doctor", action="store_true", help="Skip the post-install Codex connectivity check.")
    args = parser.parse_args(argv)

    if args.uninstall:
        result = uninstall_from_config(args.config, server_name=args.name, dry_run=args.dry_run)
        if result["removed"]:
            print(f"[OK] Removed '{args.name}' from {result['config_path']}.")
            if result["backup_path"]:
                print(f"[INFO] Backup saved to: {result['backup_path']}")
            print("Restart Antigravity for changes to take effect.")
        else:
            print(f"[INFO] '{args.name}' was not found in {result['config_path']}; nothing to remove.")
        return 0

    if not SERVER_SCRIPT.is_file():
        print(f"[ERROR] Server entrypoint not found: {SERVER_SCRIPT}", file=sys.stderr)
        return 1

    result = install_to_config(
        args.config,
        server_name=args.name,
        python_exe=sys.executable,
        server_script=SERVER_SCRIPT,
        auto_release=not args.no_auto_release,
        dry_run=args.dry_run,
    )

    if args.dry_run:
        print("[DRY-RUN] Planned config entry (no files modified):")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print(f"[OK] Registered '{args.name}' in Antigravity global MCP config:")
    print(f"     Config : {result['config_path']}")
    print(f"     Python : {result['entry']['command']}")
    print(f"     Script : {result['entry']['args'][0]}")
    if result["backup_path"]:
        print(f"     Backup : {result['backup_path']}")

    if not args.skip_doctor:
        print("\n[CHECK] Running local Codex environment & auth self-check...")
        ok, output = run_doctor(sys.executable, SERVER_SCRIPT)
        if ok:
            print("[OK] Codex doctor check passed.")
            print("\nInstallation complete. Quit and reopen Antigravity to start using Codex.")
            return 0
        print("[WARN] MCP config was written, but Codex doctor check did not pass:")
        if output:
            print(output)
        print("\nMake sure the official OpenAI Codex CLI is installed and signed in (`codex login`),")
        print("then quit and reopen Antigravity.")
        return 0

    print("\nConfig written. Quit and reopen Antigravity to start using Codex.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
