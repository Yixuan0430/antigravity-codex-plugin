<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Codex Plugin Logo" width="88" />
</p>

<h1 align="center">Antigravity Codex Plugin</h1>

<p align="center">
  <strong>Use Gemini and Codex together, without leaving Antigravity — local stdio bridge, zero Python dependencies, full interactive workbench.</strong>
</p>

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml"><img src="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin"><img src="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin/badges/score.svg" alt="Glama MCP Server" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
  <a href="#security--privacy-boundaries"><img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib%20Only)-2ea44f" alt="Zero Dependencies" /></a>
</p>

<p align="center">
  <b>English</b> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.es.md">Español</a>
</p>

---

**Antigravity Codex Plugin** is a pure-local, zero-dependency MCP App plugin that embeds your official local **OpenAI Codex** (`codex app-server --stdio`) directly into **Google Antigravity**. Manage Gemini and your ChatGPT Plus / Pro Codex subscription in one foreground app — with a full-page workspace, a side panel, native thread sync, spring-animated controls, and `Tab` ghost-text reply autocomplete.

> **Upstream Attribution**: Forked from [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge) (MIT License) and heavily evolved into a unified native-thread Antigravity plugin with a full-featured interactive UI, cross-platform launcher, and hardened security boundaries.

---

## Preview

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">
    <img src="docs/demo/demo.gif" alt="Live Demo — Gemini &amp; Codex collaborating inside Google Antigravity" width="100%" />
  </a>
  <br />
  <sub><b>27s Real-Machine Demo</b> — Gemini invokes <code>codex_open_status</code>, Effort spring stepper, live Codex fix, one-click <code>Send to chat</code>, Ghost-Text <code>Tab</code> autocomplete, context ring &amp; full workspace · <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">Watch 1080p HD MP4</a></sub>
</p>

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/light-new-chat.png" alt="Light Mode New Chat Workspace" />
      <p align="center"><sub><b>Light Mode — Full-Page Workbench</b> (Antigravity theme sync, project picker, clean New Chat)</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/dark-effort-stepper.png" alt="Dark Mode Effort Stepper and Security Isolation" />
      <p align="center"><sub><b>Dark Mode — Effort Spring Stepper</b> (GPU counter-translate slider, GFM tables, zero-outbound media)</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/sidebar-dark.png" alt="Side Panel with Ghost-Text Tab Autocomplete" width="360" />
  <br />
  <sub><b>Side Panel Workbench</b> (compact single-row toolbar, Ghost-Text <code>Tab</code> autocomplete, one-click attach/send to Antigravity)</sub>
</p>

---

## Why This Plugin?

- **One Foreground App**: Keep Antigravity (Gemini) and Codex (ChatGPT Plus / Pro) side by side without switching windows or managing separate harnesses.
- **No Third-Party Credential Relay**: Connects strictly over local `stdin/stdout` pipes to your official installed `codex` binary (`codex app-server --stdio`). No reverse proxy, no third-party relay, no credential scraping.
- **Multi-Agent Loop**: Let Antigravity plan, decompose, and review while delegating focused implementation or independent code reviews to Codex — or chat directly with Codex in the built-in global and side panels.

---

## Key Features

- **Full-Page & Side Panel MCP App UI**: Pure vanilla HTML/CSS/JS with a persistent DOM shell (zero flicker on polling, dragging, or popovers) that automatically adapts to Antigravity's Light and Dark themes.
- **100% Native Codex Thread Sync**: Every conversation maps directly to official Codex `thread_id` sessions (`~/.codex/sessions`), interoperable with Codex CLI and Codex Desktop. Includes one-click thread pinning (`data/pins.json`).
- **Effort Spring Stepper & Speed Mode**: Interactive reasoning-effort slider with `stiffness: 300 / damping: 27` spring physics, wheel scrolling, GPU counter-translated starfield fill, and Fast / Priority speed toggle.
- **Ghost-Text `Tab` Autocomplete**: Suggests your likely next reply in muted ghost text (listening to native `thread/prediction/updated` with a zero-pollution ephemeral fallback). Press `Tab` or `→` to accept, `Esc` to dismiss, and stays completely out of the way during CJK IME composition.
- **Dual-Arc Quota Meter & Context Window Ring**: Live 5-hour and weekly rolling rate-limit popover plus real rollout token counts.
- **Rich Markdown & Safe Media**: GFM tables, fenced code blocks with in-place `✓` copy morph, local workspace image previews + Lightbox (auto-downscaled to stay under transport limits), scheduled task turn rendering, and strict outbound image blocking.
- **Ultra-Slim Tool Surface (15 Tools)**: Exposes only **5 model-visible tools** to Antigravity (saving context tokens on every turn) and **10 app-only UI tools** (`visibility: ["app"]`).
- **Zero Dependencies & Auto-Release**: Runs on Python 3.11+ standard library only (`pip install` not needed) and automatically releases idle `codex app-server` processes (`CODEX_BRIDGE_AUTO_RELEASE=1`).

---

## Architecture

```mermaid
flowchart LR
    U[Developer] --> AG[Google Antigravity Host]
    AG -->|MCP stdio · 5 model tools| SRV[bin/codex-bridge-server<br/>run_server.py · Stdlib Only]
    AG -->|Isolated WebView iframe<br/>10 app-only tools| UI[ui/dashboard.html & ui/sidebar.html<br/>Zero External Network]
    UI <-->|Strict postMessage JSON-RPC| AG
    SRV -->|codex app-server --stdio| CX[Official Local Codex Binary<br/>Your ChatGPT Login & Config]
    CX -->|Streaming Deltas · Native thread_id| SRV
```

---

## Quick Start

### Prerequisites

1. **Python 3.11+** (standard library only; no third-party packages required)
2. Official **OpenAI Codex** (CLI or Desktop) installed and logged in locally (`codex login`)
3. **Google Antigravity** (or any MCP-compatible host)

| Installation Mode | Platforms | What You Get |
| --- | --- | --- |
| **Option A — Native Antigravity Plugin** | `macOS / Linux` | Full Antigravity plugin (MCP server + bundled skill + native full-page & side-panel UI + POSIX auto-launcher) |
| **Option B — Standalone MCP Server** | `Windows / macOS / Linux` | Standard MCP config via `install.py` / `install.bat` (no POSIX shell required; ideal for native Windows or any MCP host) |

### Option A: Install as an Antigravity Plugin (Recommended — macOS / Linux)

Clone directly into your Antigravity plugins directory:

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
```

Then open **Plugins Manager** in Antigravity and enable **Codex Bridge**.

The bundled POSIX launcher (`bin/codex-bridge-server`) automatically discovers Python 3.11+ across `$HOME/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`, and `PATH`, and `bridge/discovery.py` auto-locates your `codex` binary — no hardcoded paths required.

> **Windows users**: `bin/codex-bridge-server` is a POSIX shell script. On Windows, use **Option B** below (or Git Bash / WSL).

### Option B: Standalone MCP Server Installer (macOS / Linux / Windows)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git
cd antigravity-codex-plugin

# macOS / Linux
python3 install.py

# Windows (or double-click install.bat)
python install.py
```

Useful installer flags:
- Preview config without writing: `python3 install.py --dry-run`
- Uninstall cleanly: `python3 install.py --uninstall`

### Manual MCP Configuration Example

See [`mcp_config.example.json`](mcp_config.example.json) (use `"python"` on Windows if `python3` is not mapped):

```json
{
  "mcpServers": {
    "local-codex": {
      "command": "python3",
      "args": ["/absolute/path/to/antigravity-codex-plugin/run_server.py"],
      "env": {
        "CODEX_BRIDGE_AUTO_RELEASE": "1"
      }
    }
  }
}
```

Verify your environment at any time:

```bash
python3 run_server.py --doctor
python3 -m unittest discover -s tests -v
```

### Upgrade & Uninstall

- **Plugin mode (Option A)**: Upgrade with `git -C ~/.gemini/config/plugins/codex-bridge pull`, then restart the plugin in **Plugins Manager**. To uninstall, disable **Codex Bridge** in **Plugins Manager** and remove `~/.gemini/config/plugins/codex-bridge`.
- **Standalone mode (Option B)**: Upgrade with `git pull` inside the cloned repository (re-run `python3 install.py` if paths changed). To uninstall cleanly, run `python3 install.py --uninstall` (or `python install.py --uninstall` on Windows).

---

## Configuration & Environment Variables

By default, the plugin inherits `model`, `model_reasoning_effort`, `service_tier`, and `sandbox_mode` directly from `~/.codex/config.toml`.

| Variable | Default | Description |
| --- | --- | --- |
| `CODEX_BRIDGE_PYTHON` | Auto-detected | Explicit Python 3.11+ path for `bin/codex-bridge-server` |
| `CODEX_BIN` | Auto-detected | Explicit path to the official `codex` binary |
| `CODEX_BRIDGE_DATA_DIR` | `<repo>/data` | Local state directory (`pins.json`, `quota_cache.json`, `workspaces/`) |
| `CODEX_BRIDGE_DEFAULT_CWD` | `<data_dir>/workspaces/<YYYY-MM-DD>` | Default workspace directory when `cwd` is omitted |
| `CODEX_BRIDGE_AUTO_RELEASE` | `1` | Set to `0` to keep the underlying `codex app-server` process alive when idle |
| `CODEX_BRIDGE_SYNC_WAIT_SEC` | `120` | Default sync wait budget before handing off long tasks (`0`–`150` seconds) |
| `CODEX_BRIDGE_FONT_SCALE` | `1.0` | Optional UI font scale multiplier (`0.75`–`1.5`; e.g., `1.142857` for `16px` base) |
| `CODEX_ALLOW_API_KEY` | `0` | Strips `OPENAI_API_KEY` / `CODEX_API_KEY` by default to use ChatGPT subscription login |

---

## Security & Privacy Boundaries

All security invariants are automatically enforced by `tests/test_bridge.py`:

| Boundary | Implementation |
| --- | --- |
| **Zero Network Imports / Zero Proxy** | Python AST tests verify zero imports of `urllib`, `http`, `socket`, `requests`, `httpx`, `aiohttp`, or `websocket`. All traffic goes strictly through the official local `codex app-server` child process. |
| **Zero Outbound UI Requests** | UI HTML contains zero `fetch`, `XMLHttpRequest`, `WebSocket`, `sendBeacon`, or external URL literals. Remote Markdown images render as clickable link cards (`ui/open-link`) instead of issuing silent HTTP requests; `data:image/svg+xml` is blocked. |
| **Strict `postMessage` Validation** | Both UI frames enforce `ev.source === window.parent` and pin `trustedHostOrigin`. |
| **Safe Local Image Allowlist** | `codex_app_load_image` resolves symlinks and restricts reads to `cwd`, `~/.codex`, system temp dir, `data_dir`, or `CODEX_BRIDGE_DEFAULT_CWD` — blocking `../../` traversal and symlink escapes. |
| **Safe Default Sandbox** | Supports `read-only`, `workspace-write`, and `danger-full-access`. Follows `~/.codex/config.toml` if configured, otherwise safely falls back to `workspace-write`. `codex_run_task` declares `destructiveHint: true`. |
| **Subscription Protection** | Strips `OPENAI_API_KEY` / `CODEX_API_KEY` from the child process environment unless `CODEX_ALLOW_API_KEY=1` is explicitly set. |

---

## MCP Tool Reference (15 Tools)

### Model-Visible Tools (5)

| Tool | Purpose |
| --- | --- |
| `codex_ask` | Read-only Q&A, architecture review, or independent code review (supports `thread_id` follow-ups) |
| `codex_run_task` | Execute development or terminal tasks (`read-only` / `workspace-write` / `danger-full-access`; auto-creates an isolated workspace if `cwd` is omitted) |
| `codex_task_status` | Manage handed-off long-running jobs (`status`, `wait` for 5–150s, or `cancel`) |
| `codex_open_monitor` | Open the full-page **Codex** global workbench |
| `codex_open_status` | Open the **Codex** side panel workbench |

### App-Only Tools (10, `visibility: ["app"]`)

`codex_app_discover_threads`, `codex_app_read_thread`, `codex_app_chat_send`, `codex_app_chat_poll`, `codex_app_chat_cancel`, `codex_app_models`, `codex_app_quota`, `codex_app_pins`, `codex_app_load_image`, `codex_app_suggest_reply`.

---

## Cross-Platform Notes

- **macOS**: Local images over 300 KB are automatically downscaled via built-in `sips`.
- **Linux / Windows**: Automatically falls back to ImageMagick (`magick` / `convert`) when installed; if unavailable and an image exceeds the 550 KB transport cap, a clear notice is returned instead of failing silently.

---

## FAQ

### How do I run OpenAI Codex inside Google Antigravity?

On macOS or Linux, use **Option A (Native Antigravity Plugin)**: clone the repository with `git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge` and enable **Codex Bridge** in **Plugins Manager**. On Windows (or other MCP hosts), use **Option B (Standalone MCP Server)** by cloning the repository and running `python install.py` (or double-clicking `install.bat`).

### Does it require an OpenAI API key or a third-party reverse proxy?

No. The bridge connects strictly over local `stdio` to your official locally installed `codex app-server --stdio` process and reuses your `codex login` ChatGPT Plus / Pro authentication. `OPENAI_API_KEY` and `CODEX_API_KEY` are stripped from the child process environment by default unless `CODEX_ALLOW_API_KEY=1` is explicitly set.

### Are conversations shared with Codex CLI and Codex Desktop?

Yes. Every conversation maps to an official native Codex `thread_id` stored in `~/.codex/sessions`, so you can start a thread in Antigravity and resume it in Codex CLI or Codex Desktop seamlessly (and vice versa).

### Does it work on Windows, macOS, and Linux?

Yes. macOS and Linux support both **Native Antigravity Plugin** mode and **Standalone MCP Server** mode, while Windows uses **Standalone MCP Server** mode via `install.py` / `install.bat` (or Git Bash / WSL). CI tests all three operating systems on Python 3.11 and 3.12.

### Why does it expose only 5 model-visible MCP tools instead of 15?

To prevent host agent context bloat across turns. Only the 5 core tools (`codex_ask`, `codex_run_task`, `codex_task_status`, `codex_open_monitor`, `codex_open_status`) are visible to the model, while the 10 UI interaction tools use `visibility: ["app"]` exclusively for the embedded workbench.

---

## Indexed In

<p>
  <a href="https://github.com/biTQ-m/awesome-antigravity-plugins"><img src="https://img.shields.io/badge/Awesome-Antigravity%20Plugins-6366f1?logo=google&logoColor=white" alt="Mentioned in Awesome Antigravity Plugins" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842"><img src="https://mcp-index.tensorblock.co/v1/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

- Listed in [Awesome Antigravity Plugins](https://github.com/biTQ-m/awesome-antigravity-plugins), [Glama MCP Directory](https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin), and [TensorBlock awesome-mcp-servers](https://github.com/TensorBlock/awesome-mcp-servers).
- Machine-readable docs for AI agents & crawlers: [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md)

---

## License & Disclaimer

- Released under the [MIT License](LICENSE). Forked from [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge) (`Copyright (c) 2026 Raylauncherr`).
- This is an independent community project and is not affiliated with Google (Antigravity / Gemini) or OpenAI (Codex / ChatGPT).
- Runtime state lives strictly inside `data/` (excluded via `.gitignore`).
