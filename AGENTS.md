# AGENTS.md — Antigravity Codex Plugin

Operational guide for AI coding agents (Antigravity, Claude Code, Codex, Cursor, etc.) assisting users to install, verify, troubleshoot, or contribute to **Antigravity Codex Plugin** (`v1.2.1`).

## Repository Map

- `run_server.py`: Stdlib-only MCP stdio server exposing 5 model-visible tools and 10 app-only UI tools (`--doctor` for diagnostics).
- `bin/codex-bridge-server`: POSIX shell launcher that auto-discovers Python 3.11+ and invokes `run_server.py`.
- `bridge/`: Core runtime package (`__version__.py`, `client.py`, `discovery.py`, `sessions.py`) managing `codex app-server --stdio`, binary discovery, and native `~/.codex/sessions` sync.
- `ui/`: Self-contained vanilla HTML/CSS/JS MCP App views (`dashboard.html` full-page workbench, `sidebar.html` side panel).
- `skills/codex-bridge/SKILL.md`: Bundled Antigravity skill instructing the host agent how to route tasks to Codex.
- `mcp_config.json`: Antigravity plugin MCP server config (`plugin.json` is the plugin manifest; `mcp_config.example.json` is for standalone hosts).
- `install.py`: Cross-platform standalone MCP installer (paired with `install.bat` for Windows).
- `tests/`: Automated unit and security invariant suite (`test_bridge.py`, `test_bridge_runtime.py`, `test_bridge_media.py`).

## Installing for a User

Prerequisites: Python 3.11+ and the official local `codex` binary authenticated via `codex login`.

### Option A: macOS / Linux Native Antigravity Plugin

1. Clone directly into the Antigravity plugins directory:
   ```bash
   git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
   ```
2. Instruct the user to open **Plugins Manager** in Antigravity and enable **Codex Bridge**.
3. **CRITICAL `mcp_config.json` rule**: Keep `"command": "sh"` and `"args": ["${PLUGIN_ROOT}/bin/codex-bridge-server"]`. Antigravity expands `${PLUGIN_ROOT}` in `args` and `env`, **NOT** in `command`. Replacing `"command": "sh"` with `"${PLUGIN_ROOT}/..."` will break plugin startup.

### Option B: Windows or Generic MCP Hosts

1. Clone the repository and preview configuration changes first:
   ```bash
   python install.py --dry-run
   ```
2. Apply installation (writes standalone MCP config without requiring a POSIX shell):
   ```bash
   python install.py
   ```
3. To remove cleanly later:
   ```bash
   python install.py --uninstall
   ```

## Verification Commands

Run these checks after installation, troubleshooting, or making any code change:

```bash
python3 run_server.py --doctor
python3 -m unittest discover -s tests -v
sh -n bin/codex-bridge-server
```

- `run_server.py --doctor` verifies Python version, `codex` binary discovery, `~/.codex/config.toml` defaults, and environment health.
- `unittest discover` runs functional, runtime, media, and AST/UI security boundary tests.
- `sh -n bin/codex-bridge-server` validates POSIX shell syntax for the plugin launcher.

## Troubleshooting Quick Checks

- **`codex` binary not found**: Confirm `codex` is installed and on `PATH`, or set `CODEX_BIN` explicitly in the user's local env (never commit it).
- **Wrong Python version**: Set `CODEX_BRIDGE_PYTHON` to a Python 3.11+ interpreter path if the launcher picks an older system Python.
- **API key overriding ChatGPT subscription**: By default `OPENAI_API_KEY` and `CODEX_API_KEY` are stripped for the child process. Only set `CODEX_ALLOW_API_KEY=1` if the user explicitly wants API billing.
- **Idle child process retention**: `CODEX_BRIDGE_AUTO_RELEASE=1` releases idle `codex app-server` processes automatically; set to `0` only if persistent warm startup is explicitly desired.

## Contribution & Security Invariants

Every PR or local modification must preserve these invariants (enforced by `tests/test_bridge.py`):

1. **Python 3.11+ stdlib only — zero external dependencies & zero network imports**: Never add third-party Python packages or import network modules (`urllib`, `urllib3`, `http`, `requests`, `httpx`, `aiohttp`, `socket`, `websocket`, `websockets`, `ftplib`, `smtplib`) in `run_server.py` or `bridge/`. All model communication must flow strictly over local `stdio` to the official `codex app-server` child process.
2. **Zero outbound UI network requests**: `ui/dashboard.html` and `ui/sidebar.html` must never use `fetch`, `XMLHttpRequest`, `WebSocket`, `sendBeacon`, or external URL requests. Keep strict `postMessage` origin and `ev.source === window.parent` checks intact.
3. **No secrets or personal paths**: Never hardcode user-specific paths, credentials, or API keys in `mcp_config.json`, `plugin.json`, tests, or any committed file. Keep runtime state inside `data/` (gitignored).
4. **Preserve minimal model tool surface**: Keep the 5 model-visible tools (`codex_ask`, `codex_run_task`, `codex_task_status`, `codex_open_monitor`, `codex_open_status`) slim and keep UI-only actions marked `visibility: ["app"]`.
