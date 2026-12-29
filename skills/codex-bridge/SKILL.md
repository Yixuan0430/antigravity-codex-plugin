---
name: codex-bridge
description: 通过纯本地零反代官方 Codex app-server 桥接在 Antigravity 中调度 OpenAI Codex（提问、独立 Code Review、完整代码与终端任务执行、后台任务状态追踪及打开内置原生 Codex 面板）。当用户要求调用 Codex、让 Codex 审代码/写模块、查看 Codex 额度或打开 Codex 面板时激活。
---

# Codex Bridge 使用规范

本插件通过本地 `stdio` 管道直连本机官方 `codex app-server --stdio`（默认剥离 API Key 复用 `codex login` 官方登录态，Python 源码零网络库、零反代、闲置自动释放进程），直接对接官方原生线程体系，并内置 Antigravity MCP App 交互式工作台。

## 5 个核心工具路由

1. **`codex_ask`**（只读提问 / 方案评审 / 独立 Code Review）
   - 使用 `read-only` 沙箱（允许官方 Codex 进程按策略联网检索，不修改本地文件）。
   - 可传 `model`、`reasoning_effort`、`service_tier`、`cwd`、`thread_id`（不传则自动跟随 `~/.codex/config.toml` 本机默认配置）。
2. **`codex_run_task`**（完整代码开发 / 修改 / 终端任务执行）
   - 支持全部 3 种官方沙箱：`read-only`、`workspace-write`、`danger-full-access`（默认跟随 `~/.codex/config.toml` 的 `sandbox_mode`，未配置时安全回退 `workspace-write`）。
   - `cwd` 可选：传项目目录则在对应目录执行；未填时自动创建并使用 `<data_dir>/workspaces/<YYYY-MM-DD>`（或 `CODEX_BRIDGE_DEFAULT_CWD`）。
   - 支持传 `thread_id` 在官方原生会话上继续多轮协作。
3. **`codex_task_status`**（长任务后台接力 / 状态查询 / 取消）
   - 当 `codex_ask` 或 `codex_run_task` 超过同步等待窗口返回 `handoff: true` 与 `job_id` 时，调用本工具继续闭环：
     - `action="status"`（默认）：立即查看当前进度、已耗时与步骤。
     - `action="wait"`（`wait_sec`: 5–150）：继续等待后台任务完成并取回最终结果。
     - `action="cancel"`：向底层官方 Codex 线程发送 `turn/interrupt` 中断任务。
4. **`codex_open_monitor`**
   - 打开全局全页 **Codex 工作台**（原生历史会话、置顶、流式对话、5小时/周额度、上下文进度与 Tab 补全）。
5. **`codex_open_status`**
   - 打开右侧辅助栏 **Codex 分屏工作台**（边聊边将 Codex 回复附为当前对话上下文 + 实时进度）。

## 协作准则

1. 派发 `codex_run_task` 修改代码后，应在本地复核实际改动与测试结果后再向用户汇报。
2. 禁止向 Codex 透传敏感凭据或无关隐私文件。
