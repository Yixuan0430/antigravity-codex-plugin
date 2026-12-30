<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Codex Plugin Logo" width="88" />
</p>

<h1 align="center">Antigravity Codex Plugin</h1>

<p align="center">
  <strong>Usa Gemini y Codex juntos sin salir de Antigravity — puente stdio local, cero dependencias de Python y banco de trabajo interactivo completo.</strong>
</p>

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml"><img src="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin"><img src="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin/badges/score.svg" alt="Glama MCP Server" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
  <a href="#seguridad-y-privacidad"><img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib%20Only)-2ea44f" alt="Cero dependencias" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a> ·
  <a href="README.fr.md">Français</a> ·
  <b>Español</b>
</p>

---

**Antigravity Codex Plugin** es un plugin MCP App 100 % local y sin dependencias que integra tu binario oficial de **OpenAI Codex** (`codex app-server --stdio`) directamente dentro de **Google Antigravity**. Usa Gemini y tu suscripción de ChatGPT Plus / Pro Codex en una sola aplicación, con vista de página completa, panel lateral, sincronización nativa de hilos y autocompletado fantasma con `Tab`.

> **Atribución**: Fork de [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge) (licencia MIT), evolucionado hacia un plugin unificado basado en hilos nativos de Codex, interfaz doble interactiva, lanzador multiplataforma y seguridad reforzada.

---

## Vista previa

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">
    <img src="docs/demo/demo.gif" alt="Demo real — Gemini y Codex colaborando en Google Antigravity" width="100%" />
  </a>
  <br />
  <sub><b>Demo real de 27 s</b> — <code>codex_open_status</code>, selector Effort con resorte, corrección en vivo de Codex, <code>Send to chat</code> en un clic, autocompletado fantasma <code>Tab</code>, anillo de contexto y vista completa · <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">Ver MP4 1080p HD</a></sub>
</p>

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/light-new-chat.png" alt="Modo claro — Banco de trabajo New Chat" />
      <p align="center"><sub><b>Modo claro — Vista completa</b> (tema sincronizado con Antigravity, selector de proyecto, New Chat limpio)</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/dark-effort-stepper.png" alt="Modo oscuro — Selector de esfuerzo con resorte" />
      <p align="center"><sub><b>Modo oscuro — Selector de esfuerzo con resorte</b> (animación GPU, tablas GFM, aislamiento sin tráfico saliente)</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/sidebar-dark.png" alt="Panel lateral con autocompletado Tab" width="360" />
  <br />
  <sub><b>Panel lateral</b> (barra compacta de una línea, autocompletado fantasma con <code>Tab</code>, adjuntar/enviar en un clic a Antigravity)</sub>
</p>

---

## Características principales

- **Interfaz MCP App completa y panel lateral**: HTML/CSS/JS puros con DOM persistente (cero parpadeos) y sincronización automática con los temas claro y oscuro de Antigravity.
- **100 % compatible con hilos nativos de Codex**: Cada conversación se asigna directamente a un `thread_id` oficial (`~/.codex/sessions`), totalmente interoperable con Codex CLI y Codex Desktop, con fijado en un clic (`data/pins.json`).
- **Selector de esfuerzo con física de resorte y modo rápido**: Resorte (`stiffness: 300 / damping: 27`), cambio con rueda del ratón, campo estelar acelerado por GPU y conmutador Fast / Priority.
- **Autocompletado fantasma con `Tab`**: Sugiere tu próxima respuesta en texto atenuado (escucha nativa `thread/prediction/updated` + respaldo efímero sin contaminar el historial). Acepta con `Tab` o `→`, descarta con `Esc`, totalmente seguro con IME.
- **Medidor de cuota de doble arco y ventana de contexto**: Límites deslizantes de 5 h y semanales junto con el recuento real de tokens desde los registros rollout.
- **Superficie MCP ultraligera (15 herramientas)**: Solo **5 herramientas visibles para el modelo** (ahorra tokens de contexto en cada turno) y **10 herramientas exclusivas de la UI** (`visibility: ["app"]`).
- **Cero dependencias y liberación automática**: Funciona únicamente con la biblioteca estándar de Python 3.11+ y libera automáticamente procesos `codex app-server` inactivos (`CODEX_BRIDGE_AUTO_RELEASE=1`).

---

## Arquitectura

```mermaid
flowchart LR
    U[Desarrollador] --> AG[Host Google Antigravity]
    AG -->|MCP stdio · 5 herramientas modelo| SRV[bin/codex-bridge-server<br/>run_server.py · Solo Stdlib]
    AG -->|Iframe WebView aislado<br/>10 herramientas App-Only| UI[ui/dashboard.html & ui/sidebar.html<br/>Cero red saliente]
    UI <-->|postMessage JSON-RPC estricto| AG
    SRV -->|codex app-server --stdio| CX[Binario oficial local de Codex<br/>Sesión y config de ChatGPT]
    CX -->|Streaming · thread_id nativo| SRV
```

---

## Inicio rápido

### Requisitos previos

1. **Python 3.11+** (solo biblioteca estándar; no requiere `pip install`)
2. **OpenAI Codex** oficial (CLI o Desktop) instalado y autenticado (`codex login`)
3. **Google Antigravity** (o cualquier cliente compatible con MCP)

| Modo de instalación | Plataformas | Qué incluye |
| --- | --- | --- |
| **Opción A — Plugin nativo de Antigravity** | `macOS / Linux` | Paquete de plugin completo (servidor MCP + skill + UI de página completa y panel lateral + lanzador POSIX automático) |
| **Opción B — Servidor MCP independiente** | `Windows / macOS / Linux` | Configuración MCP estándar mediante `install.py` / `install.bat` (sin shell POSIX; recomendado para Windows nativo u otros hosts MCP) |

### Opción A: Instalar como plugin de Antigravity (recomendado — macOS / Linux)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
```

Luego activa **Codex Bridge** en **Plugins Manager**. El lanzador POSIX `bin/codex-bridge-server` detecta automáticamente Python 3.11+ y el binario `codex`.

> **Usuarios de Windows**: `bin/codex-bridge-server` es un script POSIX. En Windows usa la **Opción B** abajo (o Git Bash / WSL).

### Opción B: Instalador MCP independiente (macOS / Linux / Windows)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git
cd antigravity-codex-plugin

# macOS / Linux
python3 install.py

# Windows (o haz doble clic en install.bat)
python install.py
```

- Vista previa sin modificar archivos: `python3 install.py --dry-run`
- Diagnóstico y pruebas: `python3 run_server.py --doctor && python3 -m unittest discover -s tests -v`

### Actualización y desinstalación

- **Opción A (Plugin)**: actualiza con `git -C ~/.gemini/config/plugins/codex-bridge pull` y reinicia el plugin en **Plugins Manager**; para desinstalarlo, desactívalo y elimina `~/.gemini/config/plugins/codex-bridge`.
- **Opción B (MCP independiente)**: actualiza con `git pull` (vuelve a ejecutar el instalador si cambiaron las rutas); para desinstalarlo, ejecuta `python3 install.py --uninstall` (`python install.py --uninstall` en Windows).

---

## Variables de entorno

Hereda automáticamente `model`, `model_reasoning_effort`, `service_tier` y `sandbox_mode` desde `~/.codex/config.toml`.

| Variable | Predeterminado | Descripción |
| --- | --- | --- |
| `CODEX_BRIDGE_PYTHON` | Detección automática | Ruta explícita a Python 3.11+ para `bin/codex-bridge-server` |
| `CODEX_BIN` | Detección automática | Ruta explícita al binario oficial `codex` |
| `CODEX_BRIDGE_DATA_DIR` | `<repo>/data` | Directorio de estado local (`pins.json`, `quota_cache.json`, `workspaces/`) |
| `CODEX_BRIDGE_DEFAULT_CWD` | `<data_dir>/workspaces/<YYYY-MM-DD>` | Directorio de trabajo predeterminado si se omite `cwd` |
| `CODEX_BRIDGE_AUTO_RELEASE` | `1` | Pon `0` para mantener activo `codex app-server` en inactividad |
| `CODEX_BRIDGE_SYNC_WAIT_SEC` | `120` | Espera síncrona máxima antes de pasar a segundo plano (`0`–`150` s) |
| `CODEX_BRIDGE_FONT_SCALE` | `1.0` | Factor opcional de escala tipográfica UI (`0.75`–`1.5`, ej. `1.142857` para `16px`) |
| `CODEX_ALLOW_API_KEY` | `0` | Elimina `OPENAI_API_KEY` / `CODEX_API_KEY` por defecto para usar tu suscripción de ChatGPT |

---

## Seguridad y privacidad

- **Cero importaciones de red / Cero proxy**: Verificado mediante pruebas AST de Python (`tests/test_bridge.py`). Solo el proceso oficial local `codex app-server` realiza conexiones.
- **Cero solicitudes salientes desde la UI**: Sin `fetch`, `XMLHttpRequest` ni `WebSocket`. Las imágenes remotas de Markdown se muestran como tarjetas de enlace (`ui/open-link`) y se bloquea `data:image/svg+xml`.
- **Lista blanca estricta para imágenes locales**: `codex_app_load_image` resuelve enlaces simbólicos y limita la lectura a `cwd`, `~/.codex`, el directorio temporal del sistema, `data_dir` y `CODEX_BRIDGE_DEFAULT_CWD`.
- **Sandbox predeterminado seguro**: Soporta `read-only`, `workspace-write` y `danger-full-access`, con respaldo seguro en `workspace-write` y `destructiveHint: true` en `codex_run_task`.

---

## Herramientas MCP (15 en total)

- **Visibles para el modelo (5)**: `codex_ask`, `codex_run_task`, `codex_task_status` (`status` / `wait` / `cancel`), `codex_open_monitor`, `codex_open_status`
- **Exclusivas de la UI (10)**: `codex_app_discover_threads`, `codex_app_read_thread`, `codex_app_chat_send`, `codex_app_chat_poll`, `codex_app_chat_cancel`, `codex_app_models`, `codex_app_quota`, `codex_app_pins`, `codex_app_load_image`, `codex_app_suggest_reply`

---

## Indexado en

<p>
  <a href="https://github.com/biTQ-m/awesome-antigravity-plugins"><img src="https://img.shields.io/badge/Awesome-Antigravity%20Plugins-6366f1?logo=google&logoColor=white" alt="Mentioned in Awesome Antigravity Plugins" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842"><img src="https://mcp-index.tensorblock.co/v1/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

- [Awesome Antigravity Plugins](https://github.com/biTQ-m/awesome-antigravity-plugins)
- [Glama MCP Directory](https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin)
- [TensorBlock awesome-mcp-servers](https://github.com/TensorBlock/awesome-mcp-servers)
- Documentación legible por máquina para agentes de IA y rastreadores: [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md)

---

## Licencia y descargo de responsabilidad

- Publicado bajo [licencia MIT](LICENSE). Fork de [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge) (`Copyright (c) 2026 Raylauncherr`).
- Proyecto comunitario independiente sin afiliación oficial con Google (Antigravity / Gemini) ni OpenAI (Codex / ChatGPT).
