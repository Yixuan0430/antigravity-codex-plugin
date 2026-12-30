<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Codex Plugin Logo" width="88" />
</p>

<h1 align="center">Antigravity Codex Plugin</h1>

<p align="center">
  <strong>无需离开 Antigravity，同时使用 Gemini 与 Codex —— 纯本地 stdio 桥接、零 Python 依赖、完整交互式工作台。</strong>
</p>

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml"><img src="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin"><img src="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin/badges/score.svg" alt="Glama MCP Server" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
  <a href="#安全与隐私边界"><img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib%20Only)-2ea44f" alt="零依赖" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <b>简体中文</b> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.es.md">Español</a>
</p>

---

**Antigravity Codex Plugin** 是一个纯本地、零第三方依赖的 MCP App 插件，可将本机官方 **OpenAI Codex**（`codex app-server --stdio`）原生嵌入 **Google Antigravity**。让你在前台只开一个软件，就能同时驾驭 Gemini 与你的 ChatGPT Plus / Pro Codex 订阅 —— 内置全页与侧栏双工作台、原生历史线程互通、物理弹簧滑块动效以及聊天框 `Tab` 虚字自动补全。

> **上游致谢**：本项目 Fork 自 [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge)（MIT License），在此基础上完成了原生线程架构重构、Antigravity 原生交互双面板升级、跨平台启动器与纵深安全加固。

---

## 界面预览

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">
    <img src="docs/demo/demo.gif" alt="实机演示 — 在 Google Antigravity 中同步协作 Gemini 与 Codex" width="100%" />
  </a>
  <br />
  <sub><b>27 秒实机演示</b> — Gemini 调起 <code>codex_open_status</code>、Effort 弹簧滑块、Codex 实时流式修复、一键 <code>Send to chat</code> 回传、Ghost-Text <code>Tab</code> 补全、上下文环与全页工作台 · <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">观看 1080p 高清 MP4</a></sub>
</p>

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/light-new-chat.png" alt="浅色模式 New Chat 主工作台" />
      <p align="center"><sub><b>浅色模式 — 全页工作台</b>（自动跟随 Antigravity 主题、项目选择器、纯净 New Chat）</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/dark-effort-stepper.png" alt="深色模式 Effort 弹簧滑块与安全隔离" />
      <p align="center"><sub><b>深色模式 — 思考强度弹簧步进器</b>（GPU 反向平移滑块、GFM 表格、零外联图片隔离）</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/sidebar-dark.png" alt="侧边栏工作台与 Tab 虚字补全" width="360" />
  <br />
  <sub><b>右侧分屏工作台</b>（单行紧凑底栏、Ghost-Text <code>Tab</code> 虚字自动补全、一键附给/发送至 Antigravity 主对话）</sub>
</p>

---

## 为什么需要它？

- **前台只开一个软件**：将 Antigravity（Gemini）与 Codex（ChatGPT Plus / Pro）融在一个界面内，无需来回切窗或同时维护两套 Harness。
- **无第三方凭据中转**：严格通过本机 `stdin/stdout` 管道直连官方已安装的 `codex` 程序（`codex app-server --stdio`）。无反代、无第三方中转、不触碰 Cookie 或凭据库。
- **异构多 Agent 协作闭环**：让 Antigravity 负责需求拆解、方案规划与复核验收，将深度代码实现或独立 Code Review 交给 Codex；也可以直接在侧栏/全页工作台里与 Codex 畅聊。

---

## 核心特性

- **全页 + 右侧分屏原生工作台**：纯原生 HTML/CSS/JS，采用持久化 DOM 壳层（轮询、拖拽与浮窗零闪烁），实时同步 Antigravity 浅色与深色主题。
- **100% 官方原生线程互通**：每条对话直接绑定官方 `thread_id`（`~/.codex/sessions`），与 Codex CLI / Codex Desktop 完全同步；支持一键置顶（`data/pins.json`）。
- **物理弹簧思考强度滑块 & 极速模式**：`stiffness: 300 / damping: 27` 弹簧物理磁吸、滚轮换档、GPU 反向平移防拉扯星点填充，以及 Fast / Priority 极速档位切换。
- **聊天框 `Tab` 虚字自动补全**：在 AI 回复完成后以柔和虚字预测下一句追问（优先监听原生 `thread/prediction/updated`，零历史污染的 `ephemeral=True` 轻量兜底）。按 `Tab` 或 `→` 采纳、`Esc` 关闭，中文输入法 IME 组合态 `0ms` 瞬隐零冲突。
- **双弧额度圆环浮窗 & 上下文进度环**：实时展示 5 小时与每周滚动额度，并从官方 rollout 日志读取真实上下文 token 用量。
- **富文本 Markdown 与安全媒体**：支持 GFM 表格、代码块原地 `✓` 复制变形、工作区本地图片内联预览与灯箱（自动缩放防超传输上限）、定时任务轮次解析与远程图片零外联隔离。
- **极简 MCP 工具面（共 15 个）**：仅向主模型暴露 **5 个核心工具**（大幅节省每轮上下文 Token），另有 **10 个 App-Only 内部工具**（`visibility: ["app"]`）。
- **零依赖与自动释放**：后端仅用 Python 3.11+ 标准库（无需 `pip install`），空闲时自动释放 `codex app-server` 子进程（`CODEX_BRIDGE_AUTO_RELEASE=1`）。

---

## 架构概览

```mermaid
flowchart LR
    U[开发者] --> AG[Google Antigravity 宿主]
    AG -->|MCP stdio · 5 个主模型工具| SRV[bin/codex-bridge-server<br/>run_server.py · 纯标准库]
    AG -->|隔离 WebView iframe<br/>10 个 App-Only 工具| UI[ui/dashboard.html & ui/sidebar.html<br/>前端零外联]
    UI <-->|严格 postMessage JSON-RPC| AG
    SRV -->|codex app-server --stdio| CX[本机官方 Codex 程序<br/>复用官方登录态与配置]
    CX -->|流式增量 · 原生 thread_id| SRV
```

---

## 快速开始

### 前置条件

1. **Python 3.11+**（纯标准库，无需安装任何第三方包）
2. 本机已安装官方 **OpenAI Codex**（CLI 或 Desktop）并已完成登录（`codex login`）
3. **Google Antigravity**（或任意支持 MCP 的宿主客户端）

| 安装模式 | 适用平台 | 包含内容 |
| --- | --- | --- |
| **方式 A — 原生 Antigravity 插件** | `macOS / Linux` | 完整 Antigravity 插件（MCP Server + 内置 Skill + 全页与右侧分屏原生 UI + POSIX 自动启动器） |
| **方式 B — 独立 MCP Server** | `Windows / macOS / Linux` | 通过 `install.py` / `install.bat` 写入标准 MCP 配置（无需 POSIX Shell，适合原生 Windows 或任意 MCP 宿主） |

### 方式 A：作为 Antigravity 插件安装（推荐 — macOS / Linux）

直接克隆到 Antigravity 插件目录：

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
```

随后在 Antigravity 的 **Plugins Manager** 中启用 **Codex Bridge** 即可。

内置的 POSIX 启动器（`bin/codex-bridge-server`）会自动在 `$HOME/.local/bin`、`/opt/homebrew/bin`、`/usr/local/bin` 与 `PATH` 中定位首个 Python 3.11+，`bridge/discovery.py` 会自动探测本机 `codex` 可执行文件，全程无需手动写死路径。

> **Windows 用户提示**：`bin/codex-bridge-server` 为 POSIX Shell 脚本。Windows 环境请使用下方**方式 B**（或 Git Bash / WSL）。

### 方式 B：独立 MCP Server 一键安装（macOS / Linux / Windows 通用）

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git
cd antigravity-codex-plugin

# macOS / Linux
python3 install.py

# Windows（或直接双击 install.bat）
python install.py
```

常用参数：
- 仅预览配置不写盘：`python3 install.py --dry-run`
- 一键卸载配置：`python3 install.py --uninstall`

### 手动配置示例

参考 [`mcp_config.example.json`](mcp_config.example.json)（Windows 下可将 `command` 改为 `"python"`）：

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

自检与运行单元测试：

```bash
python3 run_server.py --doctor
python3 -m unittest discover -s tests -v
```

### 升级与卸载

- **插件模式（方式 A）**：执行 `git -C ~/.gemini/config/plugins/codex-bridge pull` 更新后，在 **Plugins Manager** 中重启插件；卸载时先在 **Plugins Manager** 中停用 **Codex Bridge**，再删除 `~/.gemini/config/plugins/codex-bridge` 目录。
- **独立模式（方式 B）**：在克隆目录执行 `git pull` 升级（若路径变更则重新运行 `python3 install.py`）；卸载时执行 `python3 install.py --uninstall`（Windows 下执行 `python install.py --uninstall`）即可干净移除配置。

---

## 配置与环境变量

插件默认直接继承 `~/.codex/config.toml` 中的 `model`、`model_reasoning_effort`、`service_tier` 与 `sandbox_mode`。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CODEX_BRIDGE_PYTHON` | 自动探测 | 为 `bin/codex-bridge-server` 手动指定 Python 3.11+ 路径 |
| `CODEX_BIN` | 自动探测 | 手动指定本机官方 `codex` 可执行文件路径 |
| `CODEX_BRIDGE_DATA_DIR` | `<repo>/data` | 本地状态目录（`pins.json`、`quota_cache.json`、`workspaces/`） |
| `CODEX_BRIDGE_DEFAULT_CWD` | `<data_dir>/workspaces/<YYYY-MM-DD>` | 未传入 `cwd` 时自动创建并使用的隔离工作目录 |
| `CODEX_BRIDGE_AUTO_RELEASE` | `1` | 设为 `0` 可禁用空闲自动释放 `codex app-server` 进程 |
| `CODEX_BRIDGE_SYNC_WAIT_SEC` | `120` | 同步工具转后台 `handoff` 前的最大等待秒数（`0`–`150`） |
| `CODEX_BRIDGE_FONT_SCALE` | `1.0` | 可选面板字号缩放倍率（`0.75`–`1.5`，如 `1.142857` 对应 `16px` 正文） |
| `CODEX_ALLOW_API_KEY` | `0` | 默认剥离 `OPENAI_API_KEY` / `CODEX_API_KEY`，强制复用官方订阅登录态 |

---

## 安全与隐私边界

所有安全红线均由 `tests/test_bridge.py` 自动化回归门禁守护：

| 安全维度 | 实现机制 |
| --- | --- |
| **零网络导入 / 零反代** | Python AST 扫描确保零导入 `urllib`、`http`、`socket`、`requests`、`httpx`、`aiohttp`、`websocket`；全部请求仅由本机官方 `codex app-server` 进程按官方协议发出。 |
| **前端零出站请求** | UI 中零 `fetch`、`XMLHttpRequest`、`WebSocket`、`sendBeacon` 或外部 URL 字面量；Markdown 远程图片渲染为可点击外链卡片（`ui/open-link`），不发静默 HTTP 请求；全面拦截 `data:image/svg+xml`。 |
| **严格 `postMessage` 校验** | 双端 UI 均校验 `ev.source === window.parent` 并锁定 `trustedHostOrigin`。 |
| **本地读图白名单防穿越** | `codex_app_load_image` 经 `resolve()` 后强制校验根目录白名单（`cwd`、`~/.codex`、系统临时目录、`data_dir` 或 `CODEX_BRIDGE_DEFAULT_CWD`），彻底拦截 `../../` 与软链接逃逸。 |
| **安全默认沙箱** | 完整支持 `read-only`、`workspace-write`、`danger-full-access`。优先遵循 `~/.codex/config.toml`，未配置时安全回退 `workspace-write`；`codex_run_task` 声明 `destructiveHint: true`。 |
| **订阅额度保护** | 默认剥离环境变量中的 `OPENAI_API_KEY` / `CODEX_API_KEY`，避免误走 API 计费。 |

---

## MCP 工具一览（共 15 个）

### 主模型可见工具（5 个）

| 工具名 | 用途 |
| --- | --- |
| `codex_ask` | 只读提问、架构评审或独立 Code Review（支持传 `thread_id` 续聊） |
| `codex_run_task` | 派发开发或终端任务（支持 3 档官方沙箱；未填 `cwd` 自动创建隔离工作区） |
| `codex_task_status` | 管理超时转后台的长任务（`status` 查询、`wait` 等待 5–150 秒、`cancel` 取消） |
| `codex_open_monitor` | 打开全页 **Codex** 全局工作台 |
| `codex_open_status` | 打开右侧 **Codex** 分屏工作台 |

### App-Only 内部工具（10 个，`visibility: ["app"]`）

`codex_app_discover_threads`、`codex_app_read_thread`、`codex_app_chat_send`、`codex_app_chat_poll`、`codex_app_chat_cancel`、`codex_app_models`、`codex_app_quota`、`codex_app_pins`、`codex_app_load_image`、`codex_app_suggest_reply`。

---

## 跨平台说明

- **macOS**：大于 300 KB 的本地大图通过系统内置 `sips` 自动等比缩放。
- **Linux / Windows**：本机安装 ImageMagick（`magick` / `convert`）时自动调用缩放；若未安装且单图超过 550 KB 传输上限，会给出清晰提示而非静默失败。

---

## 常见问题（FAQ）

### 如何在 Google Antigravity 中运行 OpenAI Codex？

在 macOS 或 Linux 上推荐使用**方式 A（原生 Antigravity 插件）**：执行 `git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge`，随后在 **Plugins Manager** 中启用 **Codex Bridge**。在 Windows（或其他 MCP 宿主）上请使用**方式 B（独立 MCP Server）**：克隆仓库后运行 `python install.py`（或双击 `install.bat`）。

### 需要 OpenAI API Key 或第三方反代吗？

不需要。插件严格通过本机 `stdio` 管道直连本机官方安装的 `codex app-server --stdio`，直接复用 `codex login` 的 ChatGPT Plus / Pro 订阅登录态。默认会从子进程环境中剥离 `OPENAI_API_KEY` 与 `CODEX_API_KEY`，除非显式设置 `CODEX_ALLOW_API_KEY=1`。

### 对话记录能与 Codex CLI 和 Codex Desktop 互通吗？

可以。每条对话均对应 `~/.codex/sessions` 中的官方原生 Codex `thread_id`，在 Antigravity 中发起的会话可直接无缝切回 Codex CLI 或 Codex Desktop 继续（反之亦然）。

### 支持 Windows、macOS 和 Linux 吗？

支持。macOS 与 Linux 同时支持原生 Antigravity 插件模式与独立 MCP Server 模式；Windows 通过 `install.py` / `install.bat` 使用独立 MCP Server 模式（也可在 Git Bash / WSL 下运行）。CI 在 Windows、macOS、Linux 三平台及 Python 3.11、3.12 上均执行测试。

### 为什么只向模型暴露 5 个 MCP 工具，而不是全部 15 个？

为了防止宿主 Agent 上下文膨胀。仅有 5 个核心工具（`codex_ask`、`codex_run_task`、`codex_task_status`、`codex_open_monitor`、`codex_open_status`）对主模型可见，其余 10 个 UI 交互工具使用 `visibility: ["app"]`，仅供内嵌工作台调用。

---

## 收录目录

<p>
  <a href="https://github.com/biTQ-m/awesome-antigravity-plugins"><img src="https://img.shields.io/badge/Awesome-Antigravity%20Plugins-6366f1?logo=google&logoColor=white" alt="Mentioned in Awesome Antigravity Plugins" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842"><img src="https://mcp-index.tensorblock.co/v1/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

- 已收录于 [Awesome Antigravity Plugins](https://github.com/biTQ-m/awesome-antigravity-plugins)、[Glama MCP Directory](https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin) 与 [TensorBlock awesome-mcp-servers](https://github.com/TensorBlock/awesome-mcp-servers)。
- 面向 AI Agent 与索引器的机读文档：[`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md)

---

## 开源协议与声明

- 基于 [MIT License](LICENSE) 开源，Fork 自 [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge)（`Copyright (c) 2026 Raylauncherr`）。
- 本项目为独立社区作品，与 Google（Antigravity / Gemini）或 OpenAI（Codex / ChatGPT）无官方隶属关系。
- 运行时本地数据严格存放于 `data/`（已加入 `.gitignore`）。
