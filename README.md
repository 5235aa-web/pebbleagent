<div align="center">

<img src="assets/logo.png" alt="PEBBLE-AGENT" width="720">

<p>
  <strong>English</strong> &nbsp;|&nbsp; <a href="README.zh-CN.md">简体中文</a>
</p>

**A light, extensible desktop AI agent with tools, skills, MCP servers, a self-maintained code knowledge base, and cross-session memory.**

<p>
  <a href="https://github.com/5235aa-web/pebbleagent/releases/latest"><img src="https://img.shields.io/github/v/release/5235aa-web/pebbleagent?style=flat-square&label=Release&labelColor=1f1f1f&color=00E676" alt="Latest Release" /></a>
  <a href="https://github.com/5235aa-web/pebbleagent/releases/latest"><img src="https://img.shields.io/github/downloads/5235aa-web/pebbleagent/total?style=flat-square&label=Downloads&labelColor=1f1f1f&color=44AAFF" alt="Downloads" /></a>
  <a href="https://github.com/5235aa-web/pebbleagent/actions/workflows/checks.yml"><img src="https://img.shields.io/github/actions/workflow/status/5235aa-web/pebbleagent/checks.yml?style=flat-square&label=checks&labelColor=1f1f1f&color=00E676" alt="checks" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-CE93D8?style=flat-square&labelColor=1f1f1f" alt="License: AGPL-3.0" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-44AAFF?style=flat-square&labelColor=1f1f1f" alt="Python 3.11+" /></a>
  <a href="https://vuejs.org/"><img src="https://img.shields.io/badge/Vue-3-00E676?style=flat-square&labelColor=1f1f1f" alt="Vue 3" /></a>
  <a href="https://tauri.app/"><img src="https://img.shields.io/badge/Tauri-2-FF6699?style=flat-square&labelColor=1f1f1f" alt="Tauri 2" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20(Web)-8A92A6?style=flat-square&labelColor=1f1f1f" alt="Platform: Windows | macOS (Web)" />
</p>

<p>
  <a href="https://github.com/5235aa-web/pebbleagent/releases/latest"><strong>Download Windows Installer (Bundled Backend, Ready to Run)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#getting-started">Getting Started</a>
  &nbsp;&middot;&nbsp;
  <a href="#option-2-run-web-ui-from-source-windows--macos">macOS Web UI</a>
</p>

</div>

> **Platform support:**
> - **Windows 10/11 (64-bit):** Fully supported for both the **Tauri 2 desktop app** (recommended via [Releases](https://github.com/5235aa-web/pebbleagent/releases/latest)) and Web UI source mode.
> - **macOS:** Verified and running cleanly in **Web UI mode** (`start_backend.sh` + Vite frontend). Desktop shell bundling is currently Windows-only because sidecar management relies on Win32 APIs.
> - **Linux:** Uses the same Python + Node Web UI workflow (untested).

---

## Changelog

**Current Version: `v1.5.2`** — View full release notes in [CHANGELOG.md](CHANGELOG.md).

`v1.5.2` expands agent coding and debugging workflows across reading, editing, language intelligence, delegation, and long-running tasks: file reading adds optional line numbers, automatic text encoding detection, and local image inspection alongside atomic multi-edit support; language server integration expands to TypeScript/JavaScript, Rust, Go, and C/C++ alongside Python with on-demand diagnostics; read-only explore and code review subagents keep heavy searches isolated with a dedicated activity viewer, per-subagent model picker, stop/history controls, and session usage tracking; and PowerShell gains managed background processes to launch dev servers or watchers, read incremental logs, send input, and terminate process trees cleanly.

<details>
<summary>Previous release summaries (<code>v1.5.1</code> &middot; <code>v1.5.0</code> &middot; <code>v1.4.9</code> &middot; <code>v1.4.8</code>)</summary>

- **`v1.5.1`**: Improved compatibility with OpenCode Go and strict OpenAI Responses gateways by keeping empty, malformed, and long truncated tool-call arguments valid JSON across live turns and restored history, fixed empty automatic session titles in `effort_only` mode, and added `delta.reasoning` streaming support.

- **`v1.5.0`**: Made **User Note** and **Personal Notebook** in the Notes panel directly editable in place—auto-expanding smoothly to fit text and saving automatically on blur—and fixed a rare timeout when permission approvals are answered immediately during automated or CLI runs.
- **`v1.4.9`**: Fixed built-in browser alignment when collapsing the right panel and restored smooth drag-resizing with larger size limits; made the command output drawer taller with unified scrolling; and streamlined the Code Agent's instructions and built-in tools for cleaner, more accurate coding sessions.
- **`v1.4.8`**: Fixed MCP session persistence visibility on restart by resolving Pebble's active project when `cwd` is omitted, and updated Windows installer hooks to stop running `pebble.exe` processes cleanly before upgrades.

</details>

---

## Features

- **Code Knowledge Base (CKB).** The agent indexes your repository into a chaptered knowledge base, verifies it against the source, and keeps it in sync as the project evolves.
- **External agent orchestration (CLI & MCP Server).** Ships with a lightweight standalone `pebble.exe` (~517 KB) so other AI clients (Claude Desktop, Claude Code, DSH, Codex, Antigravity, etc.), scripts, and automation workflows can delegate tasks to Pebble Agent. Supports both a console CLI (`pebble run --cwd ... --permission-mode read-only|auto --json|--stream-json`, `daemon`, `sessions`, `path-install`) and a standard MCP stdio server (`pebble mcp`) exposing 7 self-describing tools (`pebble_run_task`, `pebble_status`, `pebble_list_agents`, `pebble_list_models`, `pebble_list_sessions`, `pebble_get_session`, `pebble_interrupt_session`) — automatically attaching to an open Pebble desktop window for live UI visibility and built-in browser access, or spawning the backend headlessly when the app is closed.
- **Cross-session experience ledger.** Corrections, constraints, and preferences you express during work become evidence-backed entries in a local SQLite ledger. Later turns recall the relevant ones by full-text relevance plus tool and path context, and superseded entries are retired automatically. Capture and recall run on rules, not extra model calls.
- **Snapshot & rollback.** Every write is snapshotted before it happens; diffs are tracked per file, and you can roll back a single file or an entire change set — with an undo for the rollback itself.
- **Permission & audit system.** Three permission modes (manual, auto, read-only), rule sets with `tool:pattern` matching, a path whitelist, fail-closed checks, and a tamper-evident audit log (chained checksums) for every sensitive operation.
- **Skills and MCP servers.** Two bundled skills (`ckb` and `frontend-design`) load on demand; MCP servers over stdio, SSE, HTTP, or WebSocket are installed with sha256 verification and approved per project. Both are extensible from the installed app with no source build required, and you do not have to touch a file yourself: ask the agent to add a skill or an MCP server and it writes the `SKILL.md` under `~/.pebble/skills/<name>/` or the `mcpServers` entry in `~/.pebble/.mcp.json` for you. A user skill with the same name overrides the bundled one, and a new MCP entry waits in the MCP panel until you approve it before anything is launched.
- **Real-time cost tracking.** Per-model pricing with peak/off-peak tiers (including Chinese statutory holidays) and cache-hit accounting, updated live per conversation.
- **HTML preview with feedback bridge.** Generated HTML pages render in a sandboxed preview; click any element to leave a comment, and the agent iterates on the page from your annotations.
- **Streaming agent chat with full execution visibility.** Reasoning, tool calls, file changes, and results unfold as a step-by-step timeline instead of a black box.
- **Full UI theming.** Pick any color and the whole palette adapts instantly across the entire interface.
- **Desktop-grade shell.** A frameless Tauri 2 window, a WebSocket JSON-RPC 2.0 protocol, and a self-contained Python backend shipped as a sidecar.

## Screenshots

<p>
  <img src="assets/png1.png" alt="PebbleAgent desktop interface" width="1000">
</p>

<p>
  <img src="assets/png2.png" alt="PebbleAgent desktop interface, conversation view" width="1000">
</p>

<p>
  <img src="assets/png3.png" alt="PebbleAgent desktop interface, current release" width="1000">
</p>

<p>
  <img src="assets/png4.png" alt="PebbleAgent desktop interface, current release" width="1000">
</p>

## Architecture

```mermaid
flowchart LR
    UI["Vue 3 + Pinia<br/>(Tauri 2 webview)"] -->|"WebSocket · JSON-RPC 2.0"| GW["Python Gateway"]
    GW --> AG["Agent Core"]
    AG --> TL["Tool System"]
    AG --> MCP["MCP Servers"]
    AG --> LLM["LLM Providers"]
    GW --> DB[("SQLite")]
```

## Getting Started

### Option 1: Windows Desktop Installer (Recommended)

The fastest way to use PebbleAgent on Windows — **no Python, Node.js, or Rust required**, as the Python backend is bundled directly inside the installer:

1. Download the latest Windows installer (`.exe`) from [**Releases**](https://github.com/5235aa-web/pebbleagent/releases/latest).
2. Run the installer *(if Windows SmartScreen prompts for an unsigned build, click **More info → Run anyway**)* and launch **PebbleAgent**.
3. Open **Settings** in the app to configure your LLM provider & API key (or edit `llm_providers.json` in `%USERPROFILE%\.pebble\`), choose a workspace folder, and start chatting.

*(Note: Node.js is only needed later if you install `npx`-based MCP servers.)*

---

### Option 2: Run Web UI from Source (Windows & macOS)

#### Prerequisites

- **Python** 3.11+
- **Node.js** 18+ (for the Vue frontend and optional `npx`-based MCP servers)

#### 1. Clone & Install Dependencies

```bash
git clone https://github.com/5235aa-web/pebbleagent.git
cd pebbleagent

pip install -r requirements.txt

cd frontend
npm install
cd ..
```

`requirements.txt` includes everything needed to start the backend and chat. Optional extras (`pypdf` for PDF attachments, `psutil` for CPU/memory telemetry, and `playwright` for optional browser automation) can be installed with:

```bash
pip install -r requirements-optional.txt
```

#### 2. Launch Backend + Web UI

**On Windows (one-click script):**

```bat
start_gui.bat
```

This starts the Python backend (`ws://127.0.0.1:19876`) and the Vite dev server (`http://localhost:5180`).

**On macOS (verified Web UI workflow — two terminals):**

Terminal 1 (Python backend):

```bash
chmod +x start_backend.sh
./start_backend.sh
```

Terminal 2 (Vite Web UI):

```bash
cd frontend
npm run dev
```

Open **http://localhost:5180** in your browser. The dev server injects the gateway token automatically, so no extra configuration is needed. On macOS, `powershell` is omitted and `execute_code` (`language="bash"`) handles shell execution.

---

### Option 3: Desktop Development & Installer Build (Windows Only)

<details>
<summary><strong>For developers: run Tauri in dev mode or build the Windows NSIS installer from source</strong></summary>

> Requires the **Rust** toolchain. Sidecar management in `frontend/src-tauri/src/lib.rs` uses Win32 APIs, so the desktop shell builds on Windows only.

To launch the Tauri shell in development mode, start the Python backend first (`start_backend.bat`) and then run:

```bash
cd frontend
npx tauri dev
```

To package a standalone Windows installer:

1. Bundle the Python backend with PyInstaller:

```bash
pyinstaller pebble-backend.spec
```

2. Copy the binary next to the Tauri shell with the Windows target triple:

```bat
copy dist\pebble-backend.exe frontend\src-tauri\binaries\pebble-backend-x86_64-pc-windows-msvc.exe
```

3. Build the Tauri bundle:

```bash
cd frontend
npx tauri build
```

</details>

## Configuration

All runtime data lives in `~/.pebble/` (`%USERPROFILE%\.pebble\` on Windows; override with the `PEBBLE_HOME` environment variable).

- **LLM providers** — providers, API keys, models, and reasoning effort are configured in `llm_providers.json` or from the in-app settings.
- **Skills** — bundled skills ship inside the app. Ask the agent to add one and it writes `~/.pebble/skills/<name>/SKILL.md`; a user skill with the same name overrides the bundled copy.
- **MCP servers** — the MCP panel installs and manages servers; tokens and executable paths are stored in `~/.pebble/.mcp.json`. Ask the agent to add a server and it writes the entry, which then appears in the panel and waits for your approval before it is launched.
- **Permissions** — modes and `tool:pattern` rules live in `permission_rules.json`; the path whitelist in `path_whitelist.json`.
- **Pricing** — the per-model price table (with peak/off-peak tiers) is in `model_pricing.json`; holiday data in `cn_holidays.json`.

## Project Structure

```
gateway/          Python WebSocket gateway (JSON-RPC, sessions, permissions)
agent_core/       Agent core (chat service, built-in tools, orchestration, experience ledger, snapshots)
skills/           Bundled skills (ckb, frontend-design)
knowledgesource/  Code knowledge base (chaptered)
frontend/         Orbit frontend (Vue 3) + Tauri 2 desktop shell
tests/            Standalone verification tests (python tests/run_all.py)
```

## Tests

Standalone verification tests live in `tests/` and need no framework — each file runs on its own and exits non-zero on failure:

```bash
python tests/run_all.py    # Python tests (tool policy, compaction, billing, ...)
node tests/run_all.mjs     # JS tests (fold algorithm, WS recovery, UI formulas, ...)
```

Three billing/holiday regression scripts (`peb_check_*.py`) sit at the repo root and follow the same exit-code convention. All of the above, plus a full `compileall` syntax check and a `vue-tsc` type check, run in CI on every push (`.github/workflows/checks.yml`).

## License

Licensed under the [GNU Affero General Public License v3.0](LICENSE).
