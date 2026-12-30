<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Codex Plugin Logo" width="88" />
</p>

<h1 align="center">Antigravity Codex Plugin</h1>

<p align="center">
  <strong>Antigravity를 떠나지 않고 Gemini와 Codex를 함께 사용 — 로컬 stdio 브리지, Python 의존성 제로, 완전한 인터랙티브 워크벤치.</strong>
</p>

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml"><img src="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin"><img src="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin/badges/score.svg" alt="Glama MCP Server" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
  <a href="#보안-및-개인정보-경계"><img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib%20Only)-2ea44f" alt="Zero Dependencies" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <b>한국어</b> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.es.md">Español</a>
</p>

---

**Antigravity Codex Plugin**은 로컬에 설치된 공식 **OpenAI Codex**(`codex app-server --stdio`)를 **Google Antigravity** 내부에 직접 통합하는 순수 로컬·무의존성 MCP App 플러그인입니다. 하나의 앱에서 Gemini와 ChatGPT Plus / Pro Codex 구독을 함께 관리할 수 있습니다.

> **업스트림 출처**: 본 프로젝트는 [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge)(MIT License)에서 포크되어, 공식 네이티브 스레드 통합, 전체 화면 및 사이드 패널 워크벤치, 크로스플랫폼 런처, 보안 경계 강화로 발전되었습니다.

---

## 미리보기

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">
    <img src="docs/demo/demo.gif" alt="실기 데모 — Google Antigravity 안에서 Gemini와 Codex 협업" width="100%" />
  </a>
  <br />
  <sub><b>27초 실기 데모</b> — <code>codex_open_status</code> 호출, Effort 스프링 슬라이더, Codex 실시간 수정, 원클릭 <code>Send to chat</code>, Ghost-Text <code>Tab</code> 자동완성, 컨텍스트 링 및 전체 워크벤치 · <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">1080p HD MP4 보기</a></sub>
</p>

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/light-new-chat.png" alt="라이트 모드 New Chat 워크벤치" />
      <p align="center"><sub><b>라이트 모드 — 전체 화면 워크벤치</b> (Antigravity 테마 동기화, 프로젝트 선택기, 깔끔한 New Chat)</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/dark-effort-stepper.png" alt="다크 모드 Effort 스프링 슬라이더" />
      <p align="center"><sub><b>다크 모드 — 추론 강도 스프링 슬라이더</b> (GPU 역평행 이동, GFM 표, 외부 이미지 통신 차단)</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/sidebar-dark.png" alt="사이드 패널과 Ghost-Text Tab 자동완성" width="360" />
  <br />
  <sub><b>사이드 패널 워크벤치</b> (1줄 컴팩트 툴바, <code>Tab</code> 고스트 텍스트 자동완성, Antigravity 대화에 원클릭 첨부)</sub>
</p>

---

## 주요 기능

- **전체 화면 & 사이드 패널 MCP App UI**: 순수 바닐라 HTML/CSS/JS와 영구 DOM 셸(폴링·드래그 시 깜박임 없음)로 구현되었으며, Antigravity 라이트/다크 테마와 실시간 동기화됩니다.
- **100% 공식 네이티브 스레드 연동**: 모든 대화가 공식 Codex `thread_id`(`~/.codex/sessions`)에 직접 매핑되어 Codex CLI / Desktop과 완벽히 호환됩니다. 원클릭 핀 고정(`data/pins.json`) 지원.
- **추론 강도 스프링 슬라이더 & 고속 모드**: `stiffness: 300 / damping: 27` 물리 스프링, 마우스 휠 전환, GPU 합성 스타필드 효과, Fast / Priority 토글을 제공합니다.
- **고스트 텍스트 `Tab` 자동완성**: 응답이 끝나면 다음 답장 제안을 연한 텍스트로 표시합니다(공식 `thread/prediction/updated` 우선 + 히스토리 오염 없는 `ephemeral=True` 폴백). `Tab` / `→`로 수락, `Esc`로 닫기, 한글 IME 조합 중에는 `0ms`로 즉시 숨겨져 입력 충돌이 없습니다.
- **듀얼 아크 사용량 미터 & 컨텍스트 링**: 5시간 및 주간 롤링 한도 팝오버와 실제 rollout 토큰 사용량을 표시합니다.
- **초경량 MCP 도구 구성(총 15개)**: 메인 모델에 **5개 핵심 도구**만 노출해 컨텍스트 토큰을 절약하며, UI 전용 **10개 App-Only 도구**(`visibility: ["app"]`)로 깔끔하게 분리했습니다.
- **외부 의존성 제로 & 유휴 자동 해제**: Python 3.11+ 표준 라이브러리만으로 동작(`pip install` 불필요)하며 유휴 상태에서는 `codex app-server` 프로세스를 자동 해제합니다(`CODEX_BRIDGE_AUTO_RELEASE=1`).

---

## 아키텍처

```mermaid
flowchart LR
    U[개발자] --> AG[Google Antigravity 호스트]
    AG -->|MCP stdio · 모델 도구 5개| SRV[bin/codex-bridge-server<br/>run_server.py · 표준 라이브러리만 사용]
    AG -->|격리된 WebView iframe<br/>App-Only 도구 10개| UI[ui/dashboard.html & ui/sidebar.html<br/>외부 네트워크 요청 없음]
    UI <-->|엄격한 postMessage JSON-RPC| AG
    SRV -->|codex app-server --stdio| CX[로컬 공식 Codex 바이너리<br/>ChatGPT 로그인 및 설정 사용]
    CX -->|스트리밍 · 네이티브 thread_id| SRV
```

---

## 빠른 시작

### 사전 요구 사항

1. **Python 3.11+** (표준 라이브러리만 사용, 외부 패키지 불필요)
2. 로컬에 공식 **OpenAI Codex**(CLI 또는 Desktop) 설치 및 로그인(`codex login`)
3. **Google Antigravity** (또는 MCP 호환 클라이언트)

| 설치 방식 | 지원 OS | 구성 및 권장 대상 |
| --- | --- | --- |
| **방법 A — 네이티브 Antigravity 플러그인** | `macOS / Linux` | 전체 플러그인 번들(MCP 서버 + 스킬 + 전체 화면 및 사이드 패널 UI + POSIX 자동 탐색 런처) |
| **방법 B — 독립 MCP 서버** | `Windows / macOS / Linux` | `install.py` / `install.bat` 기반 표준 MCP 설정(POSIX 셸 불필요; 네이티브 Windows 또는 기타 MCP 호스트에 권장) |

### 방법 A: Antigravity 플러그인으로 설치 (권장 — macOS / Linux)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
```

Antigravity의 **Plugins Manager**에서 **Codex Bridge**를 활성화하세요. 내장 POSIX 런처(`bin/codex-bridge-server`)가 Python 3.11+와 `codex` 바이너리를 자동 탐색합니다.

> **Windows 사용자**: `bin/codex-bridge-server`는 POSIX 스크립트이므로 Windows에서는 아래 **방법 B**(또는 Git Bash / WSL)를 사용하세요.

### 방법 B: 독립 MCP 서버 설치 (macOS / Linux / Windows)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git
cd antigravity-codex-plugin

# macOS / Linux
python3 install.py

# Windows (또는 install.bat 더블클릭)
python install.py
```

- 설정 미리보기: `python3 install.py --dry-run`
- 깔끔한 제거: `python3 install.py --uninstall`
- 진단 및 테스트: `python3 run_server.py --doctor && python3 -m unittest discover -s tests -v`

### 업그레이드 및 제거

- **방법 A(네이티브 플러그인)**: `git -C ~/.gemini/config/plugins/codex-bridge pull`을 실행한 뒤 **Plugins Manager**에서 플러그인을 재시작하세요. 제거하려면 플러그인을 비활성화한 후 `~/.gemini/config/plugins/codex-bridge` 디렉터리를 삭제합니다.
- **방법 B(독립 MCP 서버)**: 저장소에서 `git pull`을 실행하세요(경로가 변경된 경우 설치 스크립트를 다시 실행). 제거하려면 `python3 install.py --uninstall`(Windows에서는 `python install.py --uninstall`)을 실행합니다.

---

## 환경 변수

기본적으로 `~/.codex/config.toml`의 `model`, `model_reasoning_effort`, `service_tier`, `sandbox_mode`를 자동 상속합니다.

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `CODEX_BRIDGE_PYTHON` | 자동 탐색 | `bin/codex-bridge-server`용 Python 3.11+ 경로 지정 |
| `CODEX_BIN` | 자동 탐색 | 공식 `codex` 바이너리 절대 경로 지정 |
| `CODEX_BRIDGE_DATA_DIR` | `<repo>/data` | 로컬 상태 디렉터리 (`pins.json`, `quota_cache.json`, `workspaces/`) |
| `CODEX_BRIDGE_DEFAULT_CWD` | `<data_dir>/workspaces/<YYYY-MM-DD>` | `cwd` 미지정 시 자동 생성되는 작업 디렉터리 |
| `CODEX_BRIDGE_AUTO_RELEASE` | `1` | `0`으로 설정 시 유휴 `codex app-server` 자동 해제 비활성화 |
| `CODEX_BRIDGE_SYNC_WAIT_SEC` | `120` | 백그라운드 전환 전 동기 대기 제한 시간 (`0`–`150`초) |
| `CODEX_BRIDGE_FONT_SCALE` | `1.0` | 선택적 UI 글꼴 배율 (`0.75`–`1.5`, 예: `16px` 기준 `1.142857`) |
| `CODEX_ALLOW_API_KEY` | `0` | 기본적으로 `OPENAI_API_KEY` / `CODEX_API_KEY`를 제거하여 구독 로그인 사용 |

---

## 보안 및 개인정보 경계

- **네트워크 라이브러리 없음 / 리버스 프록시 없음**: Python AST 테스트로 `urllib`, `http`, `socket`, `requests` 등의 임포트를 원천 차단하며, 공식 로컬 `codex app-server`만 통신을 수행합니다.
- **UI 아웃바운드 요청 제로**: `fetch`, `XMLHttpRequest`, `WebSocket`을 사용하지 않으며, 원격 Markdown 이미지는 외부 링크 카드로 표시(`ui/open-link`)하고 `data:image/svg+xml`을 차단합니다.
- **로컬 이미지 허용 경로 화이트리스트**: `codex_app_load_image`는 심볼릭 링크 해석 후 허용 루트(`cwd`, `~/.codex`, 임시 디렉터리, `data_dir`, `CODEX_BRIDGE_DEFAULT_CWD`) 내부만 허용해 경로 탐색 취약점을 차단합니다.
- **안전한 기본 샌드박스**: `read-only` / `workspace-write` / `danger-full-access` 지원. 미설정 시 `workspace-write`로 안전하게 폴백하며 `codex_run_task`에 `destructiveHint: true`를 명시합니다.

---

## MCP 도구 목록 (총 15개)

- **모델 공개 도구 (5)**: `codex_ask`, `codex_run_task`, `codex_task_status` (`status` / `wait` / `cancel`), `codex_open_monitor`, `codex_open_status`
- **App-Only 도구 (10)**: `codex_app_discover_threads`, `codex_app_read_thread`, `codex_app_chat_send`, `codex_app_chat_poll`, `codex_app_chat_cancel`, `codex_app_models`, `codex_app_quota`, `codex_app_pins`, `codex_app_load_image`, `codex_app_suggest_reply`

---

## 등재 디렉터리

<p>
  <a href="https://github.com/biTQ-m/awesome-antigravity-plugins"><img src="https://img.shields.io/badge/Awesome-Antigravity%20Plugins-6366f1?logo=google&logoColor=white" alt="Mentioned in Awesome Antigravity Plugins" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842"><img src="https://mcp-index.tensorblock.co/v1/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

- [Awesome Antigravity Plugins](https://github.com/biTQ-m/awesome-antigravity-plugins)
- [Glama MCP Directory](https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin)
- [TensorBlock awesome-mcp-servers](https://github.com/TensorBlock/awesome-mcp-servers)
- AI 에이전트 및 크롤러용 기계 판독 문서: [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md)

---

## 라이선스 및 면책 조항

- [MIT License](LICENSE)로 배포됩니다. [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge)(`Copyright (c) 2026 Raylauncherr`)의 포크입니다.
- 본 프로젝트는 독립 커뮤니티 프로젝트이며 Google(Antigravity / Gemini) 또는 OpenAI(Codex / ChatGPT)와 공식 제휴 관계가 없습니다.
