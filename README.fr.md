<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Codex Plugin Logo" width="88" />
</p>

<h1 align="center">Antigravity Codex Plugin</h1>

<p align="center">
  <strong>Utilisez Gemini et Codex ensemble, sans quitter Antigravity — pont stdio local, zéro dépendance Python, atelier interactif complet.</strong>
</p>

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml"><img src="https://github.com/Yixuan0430/antigravity-codex-plugin/actions/workflows/test.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin"><img src="https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin/badges/score.svg" alt="Glama MCP Server" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
  <a href="#sécurité-et-confidentialité"><img src="https://img.shields.io/badge/Dependencies-Zero%20(Stdlib%20Only)-2ea44f" alt="Zéro dépendance" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a> ·
  <b>Français</b> ·
  <a href="README.es.md">Español</a>
</p>

---

**Antigravity Codex Plugin** est un plugin MCP App 100 % local et sans dépendance qui intègre votre binaire officiel **OpenAI Codex** (`codex app-server --stdio`) directement dans **Google Antigravity**. Pilotez Gemini et votre abonnement ChatGPT Plus / Pro Codex au sein d'une seule application, avec vue plein écran, panneau latéral, synchronisation native des fils de discussion et complétion fantôme par `Tab`.

> **Attribution** : Forké depuis [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge) (licence MIT), puis repensé autour des fils natifs Codex, d'une double interface MCP App complète, d'un lanceur multiplateforme et d'une sécurité renforcée.

---

## Aperçu

<p align="center">
  <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">
    <img src="docs/demo/demo.gif" alt="Démo réelle — Gemini et Codex ensemble dans Google Antigravity" width="100%" />
  </a>
  <br />
  <sub><b>Démo réelle de 27 s</b> — <code>codex_open_status</code>, curseur Effort à ressort, correctif Codex en direct, <code>Send to chat</code> en un clic, complétion fantôme <code>Tab</code>, jauge de contexte et vue plein écran · <a href="https://github.com/Yixuan0430/antigravity-codex-plugin/releases/download/v1.2.1/demo.mp4">Voir en MP4 1080p HD</a></sub>
</p>

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/light-new-chat.png" alt="Mode clair — Espace New Chat" />
      <p align="center"><sub><b>Mode clair — Vue plein écran</b> (synchronisation du thème Antigravity, sélecteur de projet, New Chat épuré)</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/dark-effort-stepper.png" alt="Mode sombre — Curseur Effort à ressort" />
      <p align="center"><sub><b>Mode sombre — Curseur d'effort à ressort</b> (animation GPU, tableaux GFM, zéro requête image sortante)</sub></p>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/sidebar-dark.png" alt="Panneau latéral avec complétion Tab" width="360" />
  <br />
  <sub><b>Panneau latéral</b> (barre compacte sur une ligne, complétion fantôme <code>Tab</code>, ajout en un clic à Antigravity)</sub>
</p>

---

## Fonctionnalités clés

- **Double interface MCP App (Plein écran & Panneau latéral)** : HTML/CSS/JS natifs avec DOM persistant (aucun scintillement) et synchronisation temps réel avec les thèmes clair/sombre d'Antigravity.
- **100 % compatible avec les threads natifs Codex** : Chaque conversation correspond directement à un `thread_id` officiel (`~/.codex/sessions`), partagé avec Codex CLI et Codex Desktop, avec épinglage en un clic (`data/pins.json`).
- **Curseur d'effort à physique ressort & Mode Rapide** : Ressort (`stiffness: 300 / damping: 27`), défilement molette, champ d'étoiles GPU et bascule Fast / Priority.
- **Complétion fantôme par `Tab`** : Suggère votre prochaine réponse en texte grisé (écoute native `thread/prediction/updated` + repli éphémère sans pollution d'historique). Acceptez avec `Tab` ou `→`, masquez avec `Esc`, 100 % compatible IME.
- **Jauge de quota double arc & fenêtre de contexte** : Limites glissantes 5 h / hebdomadaire et comptage exact des tokens depuis les journaux rollout.
- **Surface d'outils MCP ultra-légère (15 outils)** : Seulement **5 outils visibles par le modèle** (économie de contexte) + **10 outils réservés à l'UI** (`visibility: ["app"]`).
- **Zéro dépendance & libération automatique** : Fonctionne uniquement avec la bibliothèque standard Python 3.11+ et libère automatiquement `codex app-server` en cas d'inactivité (`CODEX_BRIDGE_AUTO_RELEASE=1`).

---

## Architecture

```mermaid
flowchart LR
    U[Développeur] --> AG[Hôte Google Antigravity]
    AG -->|MCP stdio · 5 outils modèle| SRV[bin/codex-bridge-server<br/>run_server.py · Stdlib uniquement]
    AG -->|Iframe WebView isolée<br/>10 outils App-Only| UI[ui/dashboard.html & ui/sidebar.html<br/>Zéro réseau sortant]
    UI <-->|postMessage JSON-RPC strict| AG
    SRV -->|codex app-server --stdio| CX[Binaire officiel Codex local<br/>Session et config ChatGPT]
    CX -->|Streaming · thread_id natif| SRV
```

---

## Démarrage rapide

### Prérequis

1. **Python 3.11+** (bibliothèque standard uniquement, aucun `pip install`)
2. **OpenAI Codex** officiel (CLI ou Desktop) installé et connecté (`codex login`)
3. **Google Antigravity** (ou tout client MCP compatible)

| Mode d'installation | Plateformes | Ce qui est inclus |
| --- | --- | --- |
| **Option A — Plugin Antigravity natif** | `macOS / Linux` | Pack plugin complet (serveur MCP + skill + UI plein écran et panneau latéral + lanceur POSIX auto) |
| **Option B — Serveur MCP autonome** | `Windows / macOS / Linux` | Configuration MCP standard via `install.py` / `install.bat` (sans shell POSIX ; recommandé pour Windows natif ou d'autres hôtes MCP) |

### Option A : Installation en tant que plugin Antigravity (recommandé — macOS / Linux)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git ~/.gemini/config/plugins/codex-bridge
```

Activez ensuite **Codex Bridge** dans **Plugins Manager**. Le lanceur POSIX `bin/codex-bridge-server` détecte automatiquement Python 3.11+ et `codex`.

> **Utilisateurs Windows** : `bin/codex-bridge-server` étant un script POSIX, utilisez l'**Option B** ci-dessous (ou Git Bash / WSL).

### Option B : Installateur serveur MCP autonome (macOS / Linux / Windows)

```bash
git clone https://github.com/Yixuan0430/antigravity-codex-plugin.git
cd antigravity-codex-plugin

# macOS / Linux
python3 install.py

# Windows (ou double-cliquez sur install.bat)
python install.py
```

- Prévisualiser sans écrire : `python3 install.py --dry-run`
- Vérifier et tester : `python3 run_server.py --doctor && python3 -m unittest discover -s tests -v`

### Mise à jour et désinstallation

- **Option A (Plugin)** : mettez à jour avec `git -C ~/.gemini/config/plugins/codex-bridge pull` puis redémarrez le plugin dans **Plugins Manager** ; pour désinstaller, désactivez-le et supprimez `~/.gemini/config/plugins/codex-bridge`.
- **Option B (MCP autonome)** : mettez à jour avec `git pull` (relancez l'installateur si les chemins ont changé) ; pour désinstaller, exécutez `python3 install.py --uninstall` (`python install.py --uninstall` sous Windows).

---

## Variables d'environnement

Hérite automatiquement de `model`, `model_reasoning_effort`, `service_tier` et `sandbox_mode` depuis `~/.codex/config.toml`.

| Variable | Valeur par défaut | Description |
| --- | --- | --- |
| `CODEX_BRIDGE_PYTHON` | Détection auto | Chemin explicite Python 3.11+ pour `bin/codex-bridge-server` |
| `CODEX_BIN` | Détection auto | Chemin explicite vers le binaire officiel `codex` |
| `CODEX_BRIDGE_DATA_DIR` | `<repo>/data` | Dossier d'état local (`pins.json`, `quota_cache.json`, `workspaces/`) |
| `CODEX_BRIDGE_DEFAULT_CWD` | `<data_dir>/workspaces/<YYYY-MM-DD>` | Dossier de travail par défaut si `cwd` est omis |
| `CODEX_BRIDGE_AUTO_RELEASE` | `1` | Mettre à `0` pour conserver le processus `codex app-server` actif au repos |
| `CODEX_BRIDGE_SYNC_WAIT_SEC` | `120` | Délai d'attente synchrone maximal avant bascule en tâche de fond (`0`–`150` s) |
| `CODEX_BRIDGE_FONT_SCALE` | `1.0` | Facteur d'échelle typographique UI optionnel (`0.75`–`1.5`, ex. `1.142857` pour `16px`) |
| `CODEX_ALLOW_API_KEY` | `0` | Retire `OPENAI_API_KEY` / `CODEX_API_KEY` par défaut pour privilégier l'abonnement ChatGPT |

---

## Sécurité et confidentialité

- **Zéro import réseau / Zéro proxy** : Vérifié par analyse AST Python (`tests/test_bridge.py`). Seul le binaire local officiel `codex app-server` communique avec OpenAI.
- **Zéro requête sortante depuis l'UI** : Aucun `fetch`, `XMLHttpRequest` ou `WebSocket`. Les images Markdown distantes s'affichent en cartes-liens cliquables (`ui/open-link`) ; `data:image/svg+xml` est bloqué.
- **Liste blanche stricte pour les images locales** : `codex_app_load_image` résout les liens symboliques et restreint la lecture à `cwd`, `~/.codex`, au répertoire temporaire système, à `data_dir` et à `CODEX_BRIDGE_DEFAULT_CWD`.
- **Bac à sable par défaut sûr** : Prend en charge `read-only`, `workspace-write` et `danger-full-access`, avec repli sûr sur `workspace-write` et `destructiveHint: true` sur `codex_run_task`.

---

## Outils MCP (15 au total)

- **Visibles par le modèle (5)** : `codex_ask`, `codex_run_task`, `codex_task_status` (`status` / `wait` / `cancel`), `codex_open_monitor`, `codex_open_status`
- **Réservés à l'application UI (10)** : `codex_app_discover_threads`, `codex_app_read_thread`, `codex_app_chat_send`, `codex_app_chat_poll`, `codex_app_chat_cancel`, `codex_app_models`, `codex_app_quota`, `codex_app_pins`, `codex_app_load_image`, `codex_app_suggest_reply`

---

## Référencé dans

<p>
  <a href="https://github.com/biTQ-m/awesome-antigravity-plugins"><img src="https://img.shields.io/badge/Awesome-Antigravity%20Plugins-6366f1?logo=google&logoColor=white" alt="Mentioned in Awesome Antigravity Plugins" /></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842"><img src="https://mcp-index.tensorblock.co/v1/servers/github-yixuan0430-antigravity-codex-plugin-b45ec842/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

- [Awesome Antigravity Plugins](https://github.com/biTQ-m/awesome-antigravity-plugins)
- [Glama MCP Directory](https://glama.ai/mcp/servers/Yixuan0430/antigravity-codex-plugin)
- [TensorBlock awesome-mcp-servers](https://github.com/TensorBlock/awesome-mcp-servers)
- Documentation lisible par machine pour agents IA et robots d'indexation : [`llms.txt`](llms.txt) · [`AGENTS.md`](AGENTS.md)

---

## Licence et avertissement

- Distribué sous [licence MIT](LICENSE). Forké depuis [`Raylauncherr/antigravity-codex-bridge`](https://github.com/Raylauncherr/antigravity-codex-bridge) (`Copyright (c) 2026 Raylauncherr`).
- Projet communautaire indépendant, sans affiliation officielle avec Google (Antigravity / Gemini) ni OpenAI (Codex / ChatGPT).
