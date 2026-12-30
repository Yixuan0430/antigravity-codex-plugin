<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Codex Plugin Logo" width="88" />
</p>

<h1 align="center">Antigravity Codex Plugin</h1>

<p align="center">
  <strong>Antigravity を離れずに Gemini と Codex を併用 — ローカル stdio ブリッジ、Python 依存ゼロ、フル機能インタラクティブワークベンチ。</strong>
</p>

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml"><img src="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin"><img src="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin/badges/score.svg" alt="Glama MCP Server" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
  <a href="#セキュリティとプライバシー境界"><img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib%20Only)-2ea44f" alt="Zero Dependencies" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <b>日本語</b> ·
  <a href="README.ko.md">한국어</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.es.md">Español</a>
</p>

---

**Antigravity Codex Plugin** は、ローカルの公式 **OpenAI Codex**（`codex app-server --stdio`）を **Google Antigravity** にシームレスに統合する完全ローカル・依存ゼロの MCP App プラグインです。Gemini とご自身の ChatGPT Plus / Pro の Codex サブスクリプションを 1 つのアプリで快適に併用できます。

> **アップストリームへの謝辞**: 本プロジェクトは [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge)（MIT License）からフォークし、公式ネイティブスレッド統一、フルページ＆サイドパネル UI、クロスプラットフォーム起動ランチャー、セキュリティ強化を施したものです。

---

## プレビュー

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">
    <img src="docs/demo/demo.gif" alt="実機デモ — Google Antigravity 内で Gemini と Codex を連携" width="100%" />
  </a>
  <br />
  <sub><b>27 秒の実機デモ</b> — <code>codex_open_status</code> 起動、Effort スプリングスライダー、Codex ライブ修正、ワンクリック <code>Send to chat</code>、Ghost-Text <code>Tab</code> 補完、コンテキスト残量リング＆フルワークベンチ · <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">1080p HD MP4 を視聴</a></sub>
</p>

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/light-new-chat.png" alt="ライトモード New Chat ワークベンチ" />
      <p align="center"><sub><b>ライトモード — フルページワークベンチ</b>（Antigravity テーマ連動、プロジェクト選択、クリーンな New Chat）</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/dark-effort-stepper.png" alt="ダークモード Effort スプリングスライダー" />
      <p align="center"><sub><b>ダークモード — 推論強度スプリングスライダー</b>（GPU 逆平行移動、GFM テーブル、外部画像通信遮断）</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/sidebar-dark.png" alt="サイドパネルと Ghost-Text Tab 補完" width="360" />
  <br />
  <sub><b>サイドパネルワークベンチ</b>（1 行コンパクトツールバー、<code>Tab</code> ゴーストテキスト自動補完、Antigravity 会話へのワンクリック添付）</sub>
</p>

---

## 主な特徴

- **フルページ & サイドパネル MCP App UI**: バニラ HTML/CSS/JS と永続 DOM シェル（ポーリングやドラッグ時のちらつきゼロ）で構成され、Antigravity のライト／ダークテーマに自動同期します。
- **100% 公式ネイティブスレッド互換**: すべての会話が公式 `thread_id`（`~/.codex/sessions`）に直接紐づき、Codex CLI / Desktop と完全に共有されます。ワンクリックでのピン留め（`data/pins.json`）にも対応。
- **推論強度スプリングスライダー & 高速モード**: `stiffness: 300 / damping: 27` の物理スプリング、ホイール切替、GPU 合成のスターフィールド演出、Fast / Priority 切替に対応。
- **ゴーストテキスト `Tab` 自動補完**: 応答完了後に次の返信候補を薄いテキストで提示（公式 `thread/prediction/updated` 優先＋履歴汚染ゼロの `ephemeral=True` フォールバック）。`Tab` / `→` で採用、`Esc` で却下、日本語 IME 変換中は `0ms` で非表示になり干渉しません。
- **デュアルアーク使用量メーター & コンテキスト進捗**: 5 時間・週間ローリング使用量ポップオーバーと、rollout ログからの正確なトークン使用率表示。
- **最小限の MCP ツール構成（全 15 個）**: メインモデルへ公開するのは **5 ツールのみ**（毎ターンのコンテキスト消費を削減）、UI 専用の **10 個の App-Only ツール**（`visibility: ["app"]`）と明確に分離しています。
- **依存ゼロ & アイドル自動解放**: Python 3.11+ 標準ライブラリのみで動作（`pip install` 不要）。アイドル時には `codex app-server` プロセスを自動解放します（`CODEX_BRIDGE_AUTO_RELEASE=1`）。

---

## アーキテクチャ

```mermaid
flowchart LR
    U[開発者] --> AG[Google Antigravity ホスト]
    AG -->|MCP stdio · モデル公開 5 ツール| SRV[bin/codex-bridge-server<br/>run_server.py · 標準ライブラリのみ]
    AG -->|分離 WebView iframe<br/>App-Only 10 ツール| UI[ui/dashboard.html & ui/sidebar.html<br/>外部通信ゼロ]
    UI <-->|厳格な postMessage JSON-RPC| AG
    SRV -->|codex app-server --stdio| CX[ローカル公式 Codex バイナリ<br/>既存の ChatGPT ログインと設定]
    CX -->|ストリーミング · ネイティブ thread_id| SRV
```

---

## クイックスタート

### 前提条件

1. **Python 3.11+**（標準ライブラリのみ、外部パッケージ不要）
2. ローカルに公式 **OpenAI Codex**（CLI または Desktop）をインストールしログイン済み（`codex login`）
3. **Google Antigravity**（または MCP 対応クライアント）

| 導入方法 | 対応 OS | 含まれる内容・おすすめの用途 |
| --- | --- | --- |
| **方法 A — ネイティブ Antigravity プラグイン** | `macOS / Linux` | 完全なプラグインバンドル（MCP サーバー＋スキル＋フルページ＆サイドパネル UI＋POSIX 自動検出ランチャー） |
| **方法 B — スタンドアロン MCP サーバー** | `Windows / macOS / Linux` | `install.py` / `install.bat` による標準 MCP 設定（POSIX シェル不要。ネイティブ Windows や他の MCP ホストに推奨） |

### 方法 A: Antigravity プラグインとしてインストール（推奨 — macOS / Linux）

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
```

Antigravity の **Plugins Manager** で **Codex Bridge** を有効化してください。同梱の POSIX ランチャー（`bin/codex-bridge-server`）が Python 3.11+ と `codex` バイナリを自動検出します。

> **Windows ユーザー**: `bin/codex-bridge-server` は POSIX スクリプトのため、Windows では下の**方法 B**（または Git Bash / WSL）をご利用ください。

### 方法 B: スタンドアロン MCP サーバーとしてインストール（macOS / Linux / Windows）

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git
cd antigravity-codex-plugin

# macOS / Linux
python3 install.py

# Windows（または install.bat をダブルクリック）
python install.py
```

- 書き込み前プレビュー: `python3 install.py --dry-run`
- アンインストール: `python3 install.py --uninstall`
- 動作確認とテスト: `python3 run_server.py --doctor && python3 -m unittest discover -s tests -v`

### アップグレードとアンインストール

- **方法 A（ネイティブプラグイン）**: `git -C ~/.gemini/config/plugins/codex-bridge pull` を実行し、**Plugins Manager** からプラグインを再起動してください。アンインストールする場合は無効化してから `~/.gemini/config/plugins/codex-bridge` を削除します。
- **方法 B（スタンドアロン MCP）**: リポジトリ内で `git pull` を実行してください（パスが変わった場合はインストーラーを再実行）。アンインストールは `python3 install.py --uninstall`（Windows では `python install.py --uninstall`）を実行します。

---

## 環境変数と設定

デフォルトで `~/.codex/config.toml` の `model`、`model_reasoning_effort`、`service_tier`、`sandbox_mode` を自動継承します。

| 環境変数 | デフォルト | 説明 |
| --- | --- | --- |
| `CODEX_BRIDGE_PYTHON` | 自動検出 | `bin/codex-bridge-server` 用の Python 3.11+ パスを明示指定 |
| `CODEX_BIN` | 自動検出 | 公式 `codex` バイナリの絶対パスを手動指定 |
| `CODEX_BRIDGE_DATA_DIR` | `<repo>/data` | ローカル状態ディレクトリ（`pins.json`, `quota_cache.json`, `workspaces/`） |
| `CODEX_BRIDGE_DEFAULT_CWD` | `<data_dir>/workspaces/<YYYY-MM-DD>` | `cwd` 省略時に自動作成されるデフォルト作業ディレクトリ |
| `CODEX_BRIDGE_AUTO_RELEASE` | `1` | `0` にするとアイドル時の `codex app-server` 自動解放を無効化 |
| `CODEX_BRIDGE_SYNC_WAIT_SEC` | `120` | 長時間タスクをバックグラウンド移行する前の待機上限秒数（`0`–`150`） |
| `CODEX_BRIDGE_FONT_SCALE` | `1.0` | UI フォント倍率（`0.75`–`1.5`、例: `16px` 基準なら `1.142857`） |
| `CODEX_ALLOW_API_KEY` | `0` | デフォルトで `OPENAI_API_KEY` / `CODEX_API_KEY` を除去しサブスクリプション認証を使用 |

---

## セキュリティとプライバシー境界

- **ネットワークライブラリ不使用・リバースプロキシなし**: Python AST テストで `urllib` / `http` / `socket` / `requests` 等のインポートを完全に禁止。通信はローカルの公式 `codex app-server` のみが実行します。
- **UI からの外部通信ゼロ**: `fetch` / `XMLHttpRequest` / `WebSocket` を一切使用せず、リモート Markdown 画像は外部リンクカードとして表示（HTTP リクエスト未発生）、`data:image/svg+xml` も遮断します。
- **ローカル画像パスの厳格なホワイトリスト**: `codex_app_load_image` はシンボリックリンク解決後に許可ルート（`cwd`、`~/.codex`、一時ディレクトリ、`data_dir`、`CODEX_BRIDGE_DEFAULT_CWD`）内のみ許可し、パストラバーサルを防止します。
- **安全なデフォルトサンドボックス**: `read-only` / `workspace-write` / `danger-full-access` に対応。未設定時は安全に `workspace-write` にフォールバックし、`codex_run_task` には `destructiveHint: true` を明示しています。

---

## MCP ツール一覧（全 15 個）

- **モデル公開ツール（5）**: `codex_ask`、`codex_run_task`、`codex_task_status`（`status` / `wait` / `cancel`）、`codex_open_monitor`、`codex_open_status`
- **App-Only ツール（10）**: `codex_app_discover_threads`、`codex_app_read_thread`、`codex_app_chat_send`、`codex_app_chat_poll`、`codex_app_chat_cancel`、`codex_app_models`、`codex_app_quota`、`codex_app_pins`、`codex_app_load_image`、`codex_app_suggest_reply`

---

## 掲載ディレクトリ

<p>
  <a href="https://github.com/biTQ-m/awesome-antigravity-plugins"><img src="https://img.shields.io/badge/Awesome-Antigravity%20Plugins-6366f1?logo=google&logoColor=white" alt="Mentioned in Awesome Antigravity Plugins" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842"><img src="https://mcp-index.tensorblock.co/v1/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

- [Awesome Antigravity Plugins](https://github.com/biTQ-m/awesome-antigravity-plugins)
- [Glama MCP Directory](https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin)
- [TensorBlock awesome-mcp-servers](https://github.com/TensorBlock/awesome-mcp-servers)
- AI エージェント・クローラー向け機械可読ドキュメント: [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md)

---

## ライセンスと免責事項

- [MIT License](LICENSE) の下で公開されています。[`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge)（`Copyright (c) 2026 Raylauncherr`）のフォークです。
- 本プロジェクトは独立したコミュニティ開発プラグインであり、Google（Antigravity / Gemini）および OpenAI（Codex / ChatGPT）とは一切関係ありません。
