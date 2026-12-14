# Changelog

Every release gets a section here. `frontend/scripts/publish.mjs` copies the
section whose heading matches `version` in `frontend/src-tauri/tauri.conf.json`
into the GitHub release body **and** into the `notes` field of `latest.json`,
which is what the in-app update sheet shows before installing. Add the section
before running `npm run release`; the release stops if it is missing, because a
feed with empty notes tells the user nothing.

## 1.5.4

- Standardized all 24 built-in tool schema descriptions in `agent_core/tool_definitions.py` to concise English, reducing serialized schema overhead from 5,876 to 4,925 `cl100k_base` tokens (~16.2% reduction).

## 1.5.3

- Added runtime error telemetry to the built-in WebView2 browser (`frontend/src-tauri/src/browser.rs`, `frontend/src-tauri/src/lib.rs`, `frontend/src/data/embeddedBrowser.ts`, `agent_core/tool_impl/browser.py`, `agent_core/tool_definitions.py`, `tests/test_embedded_browser.py`): subscribed each tab to CDP `Runtime.consoleAPICalled`, `Runtime.exceptionThrown`, `Log.entryAdded`, `Network.requestWillBeSent`, `Network.responseReceived`, and `Network.loadingFailed` events, automatically surfaced new console errors, uncaught JS exceptions, and 4xx/5xx/failed network requests in `browser` snapshot/navigation/interaction/screenshot outputs, and added a read-only `browser(action="logs")` action to inspect or clear the full per-tab log buffer.
- Removed the bundled `chrome-devtools` MCP server from `.mcp.json` and `mcp_install.json` (and updated `tests/test_mcp_install_and_config.py`, `tests/test_agent_tool_policy.py`) now that the built-in desktop browser covers DOM interaction, visual screenshots, and runtime console/network error telemetry natively without external Node/Chrome dependencies.
- Standardized all 24 built-in tool schema descriptions in `agent_core/tool_definitions.py` to concise English, reducing serialized schema overhead from 5,876 to 4,925 `cl100k_base` tokens (~16.2% reduction).
- Removed the `code_review` subagent (`code_review.yaml`, `code_review_prompt.md`), keeping `explore` as the sole read-only subagent across `agent_core/agents/code_agent_prompt.md`, `agent_core/tool_definitions.py`, `agent_core/tool_impl/subagent.py`, `gateway/rpc/model.py`, and the Subagent LLM selector UI (`ComposerWrap.vue`, `panels.ts`, `SubagentToolCard.vue`).
- Added MCP progress notifications and cancellation propagation to `pebble mcp` (`cli/src/mcp.rs`, `cli/src/ops.rs`, `tests/test_cli_e2e.py`): decoupled `stdin` reading from `tools/call` worker threads so incoming `notifications/cancelled`, `ping`, and `pebble_interrupt_session` requests are handled immediately during active `pebble_run_task` runs, emitted monotonic `notifications/progress` updates when `_meta.progressToken` is provided (tool start/complete, notices, throttled streaming updates, and 3s idle heartbeats), and propagated `notifications/cancelled` to gateway `session.interrupt` while suppressing the cancelled request's response per MCP spec.
- Streamlined the Subagent UI (`frontend/src/components/ComposerWrap.vue`, `frontend/src/components/SubagentViewer.vue`, `frontend/src/styles/orbit.css`): removed the `Explore` / `Review` summary pills in the **Subagent LLM** popover header and removed the `subagent` title label and model badge from the **SubagentViewer** header bar.

## 1.5.2

- Improved file reading with optional line numbers, automatic text encoding detection, and clearer handling of binary files.
- Enabled agents to open and inspect local image files directly during a conversation.
- Added atomic multi-edit support when updating a file, while preserving the file's original encoding and line endings.
- Expanded language server support to manage separate instances per project and language (adding TypeScript/JavaScript, Rust, Go, and C/C++ alongside Python) and added on-demand diagnostics queries.
- Added read-only explore and code review subagents to keep large codebase searches out of the main conversation, along with a dedicated subagent activity viewer beside the project terminal button.
- Added background process management for PowerShell commands, letting agents start long-running dev servers or watchers, read incremental logs, send input, and stop process trees cleanly across turns.

## 1.5.1

- Fixed `400` invalid request errors (`arguments must be valid JSON`) on strict OpenAI Responses gateways by ensuring empty, malformed, and truncated tool-call arguments remain valid JSON across both live turns and restored conversation history.
- Fixed empty automatic session titles on reasoning models in `effort_only` mode by requesting `minimal` reasoning effort on the first attempt and widening the fallback token limit on retry.
- Added streaming support for providers that emit reasoning tokens under `delta.reasoning` (in addition to `delta.reasoning_content`), allowing thought traces to display properly in the UI.

## 1.5.0

- Fixed a rare timeout when permission approvals are answered immediately during automated or CLI runs.
- Enabled direct in-place editing for **User Note** and **Personal Notebook** in the Notes panel, expanding smoothly to fit content and saving automatically when you click away.

## 1.4.9

- Fixed an issue where the built-in browser drifted out of alignment when collapsing or expanding the right panel.
- Fixed dragging to resize the built-in browser and increased its maximum size limits.
- Made the command output drawer taller and merged the command and output into a single scrollable view.
- Streamlined the Code Agent's instructions and built-in tools for cleaner, more accurate coding sessions.

## 1.4.8

- Fixed MCP-initiated conversations disappearing from the desktop sidebar after restarting Pebble when the caller omits `cwd` (`cli/src/mcp.rs`, `tests/test_cli_e2e.py`): instead of inheriting the MCP host application's working directory (such as Antigravity's AppData install folder, which is not a registered Pebble workspace), `pebble_run_task` now resolves Pebble's active project via `project.list` (`resolve_active_gateway_project`) so MCP sessions stay filed under the active workspace and remain visible on restart.
- Updated Windows NSIS installer and uninstaller hooks (`frontend/src-tauri/nsis/hooks.nsh`) to terminate running `pebble.exe` processes alongside `pebble-backend-x86_64-pc-windows-msvc.exe` before copying or removing files, preventing `Error opening file for writing: pebble.exe` locks during updates when external MCP clients are connected.

## 1.4.7

- Added automatic single-session continuity by default for the MCP stdio server (`cli/src/mcp.rs`, `cli/src/ops.rs`): `pebble_run_task` now tracks `active_session_id` per MCP server process and automatically resumes the active idle session across consecutive calls even when external agents omit `session_id` (falling back smoothly to creating a fresh session if the previous session was deleted or is currently busy), while keeping CLI `pebble run` invocations isolated unless `-s/--session` is passed.
- Added an explicit `new_session` boolean parameter and updated `initialize.instructions` / `pebble_run_task` schema guidance so callers keep all related tasks inside the same Pebble session unless `new_session: true` is strictly necessary or explicitly requested by the user.
- Fixed CI lint and fresh-checkout execution in `tests/test_cli_e2e.py`: removed an unused `QuestionManager` import reported by `ruff`, added automatic `cargo build --release --manifest-path cli/Cargo.toml` when `pebble.exe` has not yet been built, and added end-to-end coverage for sticky MCP session reuse and `new_session=true`.

## 1.4.6

- Added a standalone lightweight Rust console CLI & MCP stdio server (`cli/`, `pebble.exe`, ~517 KB) bundled into Tauri release builds via `frontend/scripts/prepare-bundle.mjs` and `tauri.conf.json` (`beforeBuildCommand`), enabling external agents, scripts, and automation tools to drive Pebble Agent cleanly on Windows.
- Added headless backend lifecycle & WebSocket JSON-RPC orchestration (`cli/src/ws.rs`, `cli/src/backend.rs`, `cli/src/ops.rs`, `cli/src/client.rs`, `gateway/ws_server.py`): automatically attaches to a running desktop app at `ws://127.0.0.1:19876` (via `~/.pebble/gateway.token`, so runs also stream live in the UI) or spawns `pebble-backend` / `run_backend.py` headlessly with `CreateProcessW(..., bInheritHandles = FALSE)` pipe isolation and optional `PEBBLE_WS_HOST` / `PEBBLE_WS_PORT` overrides.
- Added CLI subcommands (`cli/src/main.rs`) and MCP stdio server (`cli/src/mcp.rs`) with 7 self-describing MCP tools (`pebble_run_task`, `pebble_status`, `pebble_list_agents`, `pebble_list_models`, `pebble_list_sessions`, `pebble_get_session`, `pebble_interrupt_session`), non-TTY permission handling (`ask | read-only | auto | deny | wait`), automatic non-interactive clarification replies, and timeout/Ctrl+C `session.interrupt` abort handling (`tests/test_cli_e2e.py`).
- **Usage — CLI (`pebble.exe`):**
  - Register install folder in Windows User `PATH`: `pebble path-install`
  - Run a task for scripts / external agents (structured JSON or NDJSON stream):
    - Read-only review: `pebble run --cwd E:\myproject --permission-mode read-only --json "Review recent changes"`
    - Full execution with timeout & session follow-up: `pebble run --cwd E:\myproject --permission-mode auto --timeout 120 --json "Fix unit test failures"`, then `pebble run -s <session_id> --json "Verify edge cases"`
    - Streaming pipe input: `echo "Summarize repo" | pebble run --stdin --stream-json`
  - Manage headless daemon & inspect state: `pebble daemon <start|stop|status>`, `pebble status`, `pebble agents`, `pebble models`, `pebble sessions`, `pebble rpc <METHOD> [JSON]`
- **Usage — MCP Server (`pebble mcp`):** Add to any MCP-compatible client config (Claude Desktop, Claude Code, Cursor, Antigravity, Windsurf, etc.):
  ```json
  {
    "mcpServers": {
      "pebble-agent": {
        "command": "<install-dir-or-cli-path>\\pebble.exe",
        "args": ["mcp", "--permission-mode", "read-only"]
      }
    }
  }
  ```
  (Use `"auto"` instead of `"read-only"` to allow file writes/commands unattended, or `"wait"` to approve prompts in an open Pebble desktop window.)

## 1.4.5

- Simplified the top live run island (`IslandWrap.vue`, `orbit.css`) by commenting out the left status pulse dot and status text while increasing the font size of the token rate, context share, cost, and timer metrics (`12px`).
- Fixed context breakdown persistence and usage metric consistency across sessions (`agent_chat_history.py`, `agent_chat_service_v2.py`, `usage.py`, `session.py`, `server.py`, `wire.ts`, `ContextPane.vue`, `IslandWrap.vue`): persisted per-conversation `context_snapshot` (`context_breakdown` and `tool_results`) and updated it on compaction, cleared stale usage/context state on session switches (`resetSessionUsage`), forwarded live cumulative session token/cache counters on `message.usage`, added image token estimates to `count_messages_tokens`, aligned `contextOut` window occupancy across the top island and Context pane, displayed sub-0.5% non-zero shares as `<1%`, and set the unknown-model fallback context window to `1,000,000`.
- Added a frosted-glass **Issues & Feedback** button and dropdown popover (`FeedbackButton.vue`, `BarActions.vue`) beside Notifications in the top bar to open the GitHub create-issue page in the system default browser via `openExternalUrl`, and replaced `Pair a device` in `CommandPalette.vue` with an `Issues & feedback` navigation command.

## 1.4.4

- Added a built-in multi-tab desktop browser powered by Tauri WebView2 (`browser.rs`, `EmbeddedBrowser.vue`, `browser_bridge.py`) with shared `~/.pebble/browser_profile` session cookies, background agent control, and a resizable/maximizable header drawer (`#embeddedBrowserBtn`) for manual CAPTCHA or login handoff.
- Replaced `web_search` with a single unified `browser(action, params)` tool (`help`, `search`, `navigate`, `snapshot`, `screenshot`, `click`, `hover`, `press_key`, `select`, `type`, `scroll`, `wait`, `back`, `tabs`, `new_tab`, `switch_tab`, `close_tab`) backed by WebView2 `CapturePreview` multimodal screenshots and CDP trusted input (`CallDevToolsProtocolMethod`), defaulting search to Google (stopping for manual CAPTCHA resolution or falling back to Bing US on load errors) while keeping schema tokens compact and prefix KV-cache stable; `fetch_url` and `browser_download` remain preserved.
- Added strict `.pebble` test isolation (`agent_core/runtime_paths.py`, `tests/__init__.py`, `tests/test_pebble_isolation.py`) using automatic temporary `PEBBLE_HOME` redirection, PEP 578 `sys.addaudithook` guards, and AST static checks so tests cannot access or modify `~/.pebble`, leaving `run_backend.py` and packaged builds unaffected.
- Ignored `**/src-tauri/**` in `frontend/vite.config.ts` to prevent `EBUSY` file-watcher crashes on Cargo build binaries during `npx tauri dev`.

## 1.4.3

- Added an integrated project terminal powered by Tauri's native Rust PTY (`portable-pty` in `pty.rs` and `lib.rs` with Job Object and exit cleanup) and an `xterm.js` floating glass slip (`ProjectTerminal.vue`, `projectTerminal.ts`), opened from a new terminal button beside `Search in messages` in the chat header (`StreamHead.vue`). Launches in the active project root directory, supports `ps`/`cmd` switching, one-click `cd` sync on project change, left/bottom/corner drag resizing, expand/restore, and Light/Dark theme synchronization.
- Moved the **Token Balance** section (total count, segmented ribbon, and `input tokens` / `cache hit` / `output tokens` / `live rate` metrics) from the right-dock Usage panel (`UsagePane.vue`) to the Context panel (`ContextPane.vue`) above `skills loaded`.
- Unified the top-bar **MCP**, **Experience Ledger**, **Notifications**, and **Appearance** sheets along with the **Forward to session** dialog (`McpPanel.vue`, `LedgerPanel.vue`, `NotifySheet.vue`, `ThemeSheet.vue`, `ForwardSessionDialog.vue`, `app.css`) with the Command Palette's frosted-glass material (`var(--glass)` + `backdrop-filter: blur(26px) saturate(1.4)` and translucent inner surfaces), and removed the redundant footer selection hint from `ForwardSessionDialog.vue`.
- Renamed the Tauri bundle `productName` from `pebble-orbit` to `pebble-agent` (`tauri.conf.json`) and updated `publish.mjs` to match the configured `productName` when selecting the built NSIS installer.
- Updated the Tauri application icons (`frontend/src-tauri/icons/`) from `PE` to `PA` across `icon-source.svg` and all generated desktop/mobile icon assets.

## 1.4.2

- Redesigned the remaining right-dock panels (`LlmPane.vue`, `UsagePane.vue`, `ContextPane.vue`, and `NotesPane.vue`) in a unified minimalist open-paper style:
  - **LLM**: Added a scrollable provider rail with edge fade masks and hover arrows, calibrated Temperature/Top P rulers, a gliding 5-stop Reasoning intensity control, streamlined OpenCode Go options (`Max Effort` and `Reasoning Mode`), and removed the agent selector.
  - **Usage**: Added an editorial spend header with interactive time horizons, a token balance ribbon, collapsible call history, and accordion-style model rate rows with 3-column per-1M pricing (`cache miss`, `cache hit`, `output`).
  - **Context**: Added a hover-synced 5-segment context allocation ledger, preloaded vs. turn-loaded skill indicators, a 6-row cap with expand/collapse for turn tool outputs, a dual session tool/memory ledger, and removed the `active agent` card.
  - **Notes**: Simplified into an open-paper layout with click-to-insert quick notes, a margin-ruled user note editor, and a timeline personal notebook.
- Added hover scroll arrows, fade masks, wheel/drag panning, and a full-width baseline to the Files snapshot ruler (`FilesPane.vue`), and stabilized right-dock width during tab switches (`app.css`).
- Streamlined the top live island (`IslandWrap.vue`) by removing task-list step progression from the capsule and removing `agent`, `model`, and the progress bar from the `Live Run` popover.
- Tuned chat transcript font sizes (`app.css`) for clearer reading (`14px` body across user bubbles and agent replies).

## 1.4.1

- Redesigned the right-dock Files panel (`FilesPane.vue`) with a minimalist open-paper layout, an interactive snapshot timeline ruler with hover preview and path dimming, `By turn` (`Turn #x`) / `By file` modes with inline filtering, flush horizontal-scrolling diffs, chat turn jump highlighting, a sticky Scope whitelist bar, and floating `data-ftip` tooltips (`FloatingTooltip.vue`).
- Increased typography and spacing across the right-dock panels (`FilesPane.vue`, `UsagePane.vue`, `ContextPane.vue`, and `NotesPane.vue`) for clearer reading.
- Extracted terminal and command execution tools (`powershell`, `execute_code`, `execute_shell`, `bash`, `shell`, `run_command`, `terminal`) out of folded process status bars into standalone clickable rows (`TerminalToolCard.vue`, `blocks.ts`, `StreamMessage.vue`), opening a live output drawer (`TerminalDrawer.vue`, `terminal.ts`, `wire.ts`) with real-time streaming output, elapsed timer, click-to-copy command, and process `Stop` (`abortToolCall`) support.

## 1.4.0
- icon change

## 1.3.9
- Optimized multiple front-end experiences.

## 1.3.8

- Removed `little_guard.py` and its per-session rate, pagination, and download count/extension limiters on `web_search`, `fetch_url`, and `browser_download`. These limits frequently blocked legitimate multi-page fetches and consecutive searches without adding real security, while permission checks and download filename/path-boundary sanitization remain in place.

## 1.3.7

- Animation change.

## 1.3.6

- Redesigned the Tauri desktop launch splash screen (`frontend/index.html`). Replaced the radial orbit and planet-comet splash animation with a pure `#000000` black screen that writes out `PEBBLEAGENT` sequentially from left to right in white single-stroke artistic lettering with a subtle pen-tip glow, reveals a pulsing `LOADING ...` indicator underneath once writing completes if the backend is still initializing, and keeps the real startup exit timing driven by `pebble:gateway-ready` (with the 12s fallback timeout).

## 1.3.5

- Cleaner chat chrome and consolidated status layout. Removed the `Pebble` header, model tag, and timestamp from agent replies (`StreamMessage.vue`), replaced the agent badge under the top-left session title with the session creation date (`YYYY/MM/DD`), removed the bottom status bar (`StatusBar.vue`), moved the gateway `connected`/`offline` indicator into the top `Live Run` island (`IslandWrap.vue`), and moved the session tool-call total into the right-dock Context panel (`ContextPane.vue`) with accurate counts across collapsed compaction segments, live tool calls, and deleted messages.
- Overhauled the HTML preview stage and annotation loop (`PreviewStage.vue`, `preview.ts`, `previewBridge.ts`). Added an `Interact | Annotate` mode toggle (defaulting to `Interact` so page controls stay clickable), injected host `--fb-*` theme variables into the iframe annotation bridge, prevented duplicate annotations on edits, broadened `mergePreviewComments` for non-accept `clarify` replies, cleared preview state on session switch, scanned collapsed compaction history and Unicode/relative paths for auto-reload, turned `@pebble-file:` directives in chat into clickable preview chips with a count badge on `#openStage`, routed desktop `Open in browser` through `file.open`, and clamped reopen geometry to prevent top-edge clipping.
- Multi-question `clarify` fixes and 5-question limit. Fixed `ClarifyCard.vue` `Skip` so skipping a question in a multi-question flow advances to the next question (submitting prior answers if the last question is skipped) instead of cancelling the entire card, raised the `clarify` question cap from 4 to 5 in `tool_definitions.py` and `tool_impl/workspace.py`, and updated `code_agent_prompt.md` so the HTML review `clarify` loop resumes after skips or direct follow-up edits.

## 1.3.4

- Inline help popovers (`HelpTip.vue`) in the right-dock Usage and LLM panels. Added clickable `?` badges beside `models · rates & windows` (explaining per-1M pricing, `CNY`/`USD` currency unit switching, configurable exchange rate, and leaving rates blank to set `ctx` only for subscription models like OpenCode Go) and beside `Providers` (step-by-step OpenCode Go subscription setup guide covering provider name, Base URL, API key, `x-opencode-session`, `effort_only`, and context window tracking).
- Multi-currency pricing, authentic cost ledger, and configurable `CNY`/`USD` exchange rate. Added a default `CNY | USD` unit toggle in `models · rates & windows` plus per-model `CNY`/`USD` pills so domestic and overseas models can coexist without manual conversion, updated `UsageTracker` and `agent_chat_history` to store each API call's real currency and convert mixed-currency summaries at the configured rate instead of summing raw numbers as `CNY`, updated default `CNY_PER_USD` to `6.67` with an editable `1 USD = … CNY` control persisted via `pricing.set_rate` / `pricing.save`, and expanded sub-cent display precision to 4 decimals (`$0.0014`) to eliminate small-amount rounding drift.

## 1.3.3

- Streamlined bundled MCP servers down to three core integrations (`github`, `codebase-memory`, `chrome-devtools`). Removed `time`, `think-tool`, `blender` and the `uv` prerequisite from `.mcp.json` and `mcp_install.json` so fresh installs ship only the active MCP toolset.
- Complete download, custom path, and token status flow in the MCP panel. Pinned `codebase-memory` (`v0.12.1`) in `mcp_install.json` with per-architecture (`amd64` / `arm64`) SHA-256 verification and direct release download URLs, added `Download` (with configurable install directory defaulting to `~/.pebble/mcp`) and `Set path` (accepting either an `.exe` file or containing folder) controls in `McpPanel.vue`, surfaced missing prerequisite download links (e.g. Node.js 18+) and runtime errors, preserved expanded server rows across refreshes, fixed token configured status (`token_configured`) so saved credentials no longer keep showing `not set`, fixed `installMcpServer` swallowing `ok: false` backend errors silently, and fixed the `UnboundLocalError` in `mcp.install_server` for `npx` / `uvx` entries.
- Redesigned the right-dock LLM configuration panel (`LlmPane.vue`). Reorganized Agent selection, Provider cards (with `+ New` in the header and `active` / `draft` / `no key` / `unsaved` indicators), and the selected provider workspace into a cleaner, more readable layout with larger inputs, an API key `Show` / `Hide` toggle, auto-expanded credentials for draft or unauthenticated cards, scoped reasoning controls, and an `OpenCode Go` request-shaping card (`Session Header`, `Max Effort`, `Reasoning Mode`, and live-validated `Extra Headers` JSON) that appears only for OpenCode-family providers.
- Fixed the Command Palette `Toggle task list` close button. Opening the task list from the palette now drives `plan.open` in the reactive store instead of toggling `.plan-open` directly on `.stream`, so clicking the card's `×` button closes it reliably even when the list is empty.

## 1.3.2

- In-place segmented process status bars on agent replies. Replaced the single top-level process bar and reply-anchor timeline with contiguous `[thinking / tool]` grouping (`groupMessageSegments`), rendering each process run in place before the prose it produced. Only the trailing active segment animates while streaming so earlier settled segments stay quiet, and messages with multiple process segments gain an `Expand all` / `Collapse all` toggle in the header.
- Cleaner chat header, message rows and user bubbles. Removed the model label from the top-left session header, removed the agent avatar and `STREAMING` indicator from assistant messages, removed the hardcoded `~ 48 tok · ⏎ send · ⇧⏎ newline` composer hint, and redesigned user message bubbles with a minimal bordered surface, no speech tail, and right-aligned actions stacked neatly below.
- Streamlined built-in tool surface from 45 to 25 tools (24 without a local LSP server). Removed overlapping directory, search, environment/process, `execute_shell`, `copy_file` and `read_structure` tools in favor of `grep`, `glob`, `ls`, `powershell` and `execute_code`, merged the 9 `lsp_*` tools into a single `lsp(action, ...)` dispatcher omitted from schemas when no local LSP binary/module is installed, and preserved process-termination confirmation prompts on `powershell` / `execute_code` commands (`taskkill`, `Stop-Process`, `kill`).
- Hardened `grep` and fixed `edit_file` block edits. `grep` now enables smart-case by default, adds `fixed_strings` (`-F`) with automatic literal fallback when regex parsing fails or metacharacter patterns match nothing, adds `include_hidden` / `no_ignore` (auto-enabled for single files and dot-prefixed paths), normalizes comma-separated globs and Windows paths, reports `truncated` and total counts, and falls back to pure-Python streaming search when `ripgrep` is missing. Fixed `tool_impl/registry.py` so `edit_file` forwards `search_block` and `replace_block`.
- Pruned bundled `skills/` from 50 down to 2 core skills (`ckb` and `frontend-design`). Removed unused video/HyperFrames, OfficeCLI, redundant UI style and methodology skill packs, unbound non-CKB mandatory `load_skill` rules in `code_agent_prompt.md` so `frontend-design` loads only on demand for explicit frontend tasks, and updated `README.md`, `THIRD_PARTY_NOTICES.md` and test suites to match.

## 1.3.1

- Collapsible process status bar on agent replies. Each assistant message now folds all reasoning blocks and tool calls into a single expandable status line under the message header, showing live progress (`Thinking…`, `Calling <tool>…`, `Responding…`) while streaming and summarized counts (plus failure counts) once settled, with lightweight reply anchors preserving interleaved order when expanded. Rendered as clean, borderless inline text without a background box or duration badge.
- Compaction no longer drops the last user message. Tool-heavy turns with more than 18 tool calls used to slice off the user prompt at the head of the turn via a 20-row tail cap, leaving only the assistant reply below the compaction divider; the full trailing turn from the last user prompt through the end is now kept intact.
- Compaction cutoffs now survive deleted messages and stay aligned across databases. `SessionStore.insert_compaction_result` locates the boundary by row rank rather than `MAX(sort_order) - kept_count` so `sort_order` gaps no longer swallow the kept user row, and the `agent_chat.db` sync count excludes `tool` rows so both stores retain the same trailing turn.

## 1.3.0

- Batch forward messages across sessions within the same project. A new Forward button beside the attachment button switches the transcript into multi-select mode for user messages, assistant replies and compaction summary cards, with a batch bar above the composer and a target session picker that supports filtering and creating new sessions.
- Selected messages are merged chronologically into one payload: read-only tool calls are excluded, only edit, write and code-execution tool records are retained with summarized arguments and details capped at 600 characters per call, and compaction summary cards are forwarded in full without truncation.
- Forwarded payloads render in a dedicated collapsible card showing the source session, structured sections with Markdown formatting, and expandable tool records instead of raw bubble text. Confirming a forward switches straight to the target session and immediately submits the merged message to run the agent.
- Switch models directly from the composer toolbar. A new model selector beside the Forward button opens upward to list configured providers and their models, stays in sync with the right-dock LLM panel (with a shortcut to open it), and applies the chosen model starting on the very next message.

## 1.2.9

- Compacting a long conversation is no longer reported as a failure just because it takes a while. The client used to stop waiting after two minutes and say nothing had been folded, even when the run was still working and finished a minute later; it now waits long enough, and when it does give up it checks what actually happened before saying anything.
- Running compaction twice in a row no longer leaves two summaries. A session that has not been spoken in since the last summary is refused with a reason instead of folding the summary into another summary.

## 1.2.8

- The project panel now fills the window instead of stopping at a fixed height, so the file list shows around twenty entries at a time rather than five.
- The project list stops at five entries and scrolls. A long registry no longer pushes the file list out of the panel.
- Files carry icons that match what they are: folders, source code, configuration, documents, images, stylesheets, archives and binaries each look different.
- Clicking a file opens it beside the tree instead of launching another program. Text arrives with line numbers and syntax colour, images open in place, and the button in the preview header still hands the file to its default app. Closing the panel closes the preview and releases what it had loaded.
- Files saved in GBK or ANSI open correctly instead of showing an error, and a very large file can no longer stall the panel: text is read up to 512 KB with a note, and images above 16 MB are refused with the reason.
- `Switch` in the panel header is now `Refresh`, which is all it ever did.

## 1.2.7

- The accent colour you pick now survives a restart. Choosing a swatch only saved it on this machine, while the theme record kept whatever was there the last time you switched between Daylight and Nightfall, and that older value was reapplied on every launch. The colour you picked last now wins, and a fresh install still inherits the theme from your other machine.

## 1.2.6

- Corrections are remembered more accurately. Ordinary technical wording such as "this only works in dev" or "must be initialised first" used to be filed as a standing rule; it no longer is, so what the agent keeps is what you actually asked it to keep.
- Rules you set early no longer fade out. Once enough preferences piled up, the oldest constraints dropped out of the text the agent reads each turn and were eventually retired, which looked like it had forgotten something you taught it. Each kind now keeps a share of that space.
- A remembered correction now says what it was correcting. "Don't do that again" used to be stored without the part explaining what "that" was; the note that reaches the agent carries it now.

## 1.2.5

- Compaction no longer comes back empty. A model that thinks before answering could spend its whole output budget deliberating and hand back nothing, which read as a silent failure. The instruction that this is a reorganising job rather than analysis work now reaches every summary request, including the multi-part path that was missing it, and an empty answer is retried once with more room before anything is reported.
- The appearance panel has three more accent colours to choose from: rose, teal-blue and slate grey.
- The project knowledge base can now be checked instead of trusted. A script reports which source files it does not know about, which entries point at files that no longer exist, and which entries name a file without saying where it lives. "Cover every file" used to be an instruction with no way to verify it.
- The agent reaches for the knowledge base before searching the project: it reads the symbol index of the chapter that owns the area to find a file, and adds the entry itself when a lookup misses, so the gap does not have to be hit twice.

## 1.2.4

- Long conversations can be compacted again. A transcript too large to summarize in one request is now handled in parts and merged, so its length decides how many requests it takes instead of whether it works at all.
- A failed compaction is now reported as a failure. When the summary request was rejected, the session used to be folded into a short placeholder and shown as a success, which is why a compacted conversation could suddenly forget everything. Nothing is folded now, the transcript stays exactly as it was, and you can run it again.
- The outcome is shown in the compact window itself, with the reason and a "Try again" button. It used to appear only as a corner notification that vanished after a few seconds, easy to miss while waiting for the run to finish.
- The "not enough messages" warning no longer appears on a conversation that clearly has history. It could show up right after opening a session and only cleared after switching away and back.
- The summary has far more room to write, so a model that thinks before answering no longer comes back empty.

## 1.2.3

- Lessons remembered from earlier conversations are now a fixed set of the ten most recent, instead of being re-picked for every message. Switching topics no longer re-bills the whole conversation, so cache hits are back around 99% rather than the low nineties. The trade-off: the set is no longer filtered for relevance to what you just asked.
- Lessons are now learned from English as well. Before this, only Chinese phrasings like 不对 / 必须 / 记住 registered, so an English conversation recorded almost nothing. English corrections, constraints, preferences and confirmations all count now, and English sentences are split correctly, so numbers like 3.14 are no longer treated as sentence breaks.
- New lessons are written in the language of the conversation that produced them, rather than always in Chinese. The block that carries them is bilingual, so it reads naturally either way and never shifts on its own.
- Old lessons that were never actually used are cleaned up at startup: anything created more than 90 days ago, never shown in the prompt, and low on confidence gets retired. Only lessons that were outside the prompt anyway are touched, so cleanup does not cost any cache hits.
- Worth knowing: some actions still cost one full re-read of the conversation, because they change the instructions sent ahead of it. Those are switching projects, editing the user note or the agent note, adding or changing a lesson, changing an agent prompt, a skill, the tool list or the MCP servers, and switching agents. Compaction counts too, since it rewrites the history, and so does a long gap between messages, because the provider's cache expires on its own.These are all normal.
- Everything else is free: a new topic, a new session, coming back to an old one, or restarting the app all keep the cache intact. Working normally in one project should sit around 99%.

## 1.2.2

- The Files tab in the right dock showed a literal `7` from the prototype: nothing in the codebase wrote to that node, so every session displayed it, even one that had edited nothing, and accepting or reverting never moved it. It now reads `files.totalFiles`, the `total_files` from `session.file_changes` (one entry per changed path, reverted snapshots excluded), the same figure the pane's `files changed` header prints, and shows nothing at zero. The binding sits on `span.cnt`, not the button, because `orbit/runtime.js` owns the `on` class it binds once per tab.
- The reasoning row could not be selected. `.th-text` took only its content width inside the flex row, so everything past the last word hit the `.thinking` container instead of a text node: the cursor stayed an arrow and a drag never started a selection. It now takes the row's spare width, carries `cursor: text` and an explicit `user-select: text`, and the sheen band drawn by `.th-text::after` is out of hit testing. The 84% fade mask now measures the row instead of the text, so a short row no longer fades its own last characters.
- Scrollbars in the right dock were always on. Two containers draw one: `.dr-content` (the vertical rail, plus the horizontal one `overflow-y: auto` implies on the other axis) and `.chg-diff`, which scrolls sideways on an expanded diff. Both thumbs are now painted transparent until the pointer enters the panel and cleared again 500ms after it leaves. Width, position and colour are unchanged, and no track is collapsed, so revealing a bar never reflows the pane under the cursor.
- The live run capsule showed a moving waveform while the session was idle: the five `.eq` bars looped from mount, with no relation to whether a turn was running. They now loop only while `.island` carries `busy`, which is `streamState.streaming`, set the moment a prompt is accepted and cleared on `message.complete`, `prompt.rejected` and interrupt. The bars therefore move for exactly the length of one turn and settle into a still glyph between turns.

## 1.2.1

- Prompt caching was silently broken on every turn. The experience block was rendered from a recall query that is the current user message, so it differed each turn, and it sat in the middle of the system prompt: everything after it, the tool schemas and the whole message history, was re-billed from scratch. On a 150k-token context the first request of each turn reported near-zero cache while the remaining iterations of the same turn hit normally, which is how the session average slid from 99% to 96% without the chat loop changing. The rendered block is now cached per `(project_id, agent_type)` and re-rendered only when a fingerprint changes: active entry count, `MAX(updated_at)`, `MAX(created_at)`, total statement length and summed confidence, plus the agent note's row count, `MAX(updated_at)` and content length. `hits` and `last_hit_at` are excluded on purpose — `mark_hits` rewrites them every turn, so including them would defeat the cache; hits are still recorded on a cache hit, keeping retirement accounting intact.
- The experience block also moved to the end of the system prompt, after the project-path instruction and the user note. It is the only section that can change between turns, and the provider caches by prefix, so a refresh now costs its own 3-4k characters instead of invalidating everything that follows it.
- The `memory.prompt` preview RPC passes `use_cache: false`. It exists to show what a given query would inject, and letting it write into the cache would push a preview block into the next real request.

## 1.2.0

- A GitHub tab in the right dock, reachable from the octocat beside Notes or from the command palette. It is icon-only because a sixth word would have pushed the tab strip past its width on a 1280px window, and the strip now scrolls when it overflows: wheel deltas map onto horizontal scroll, arrows appear only on the edge that still hides a tab, and a fade mask marks the same edge.
- The panel never talks to api.github.com. The renderer's CSP keeps it on localhost, and a personal access token has no business in a process that also renders agent-authored HTML into a sandboxed iframe, so every call goes through a new `github.*` RPC domain. All of those methods run in the thread pool: a REST round trip is 100ms to 2s, and a synchronous call would freeze the WebSocket loop, stalling streaming replies and permission prompts with it.
- The token is borrowed from the github entry the MCP panel already writes, so nobody fills the same credential twice. Only `GITHUB_*` variables are considered and the bundled `ghp_xxxx` placeholder is rejected, because a 401 from a literal placeholder reads like an auth bug rather than a missing setup step. Responses are cached by ETag, and `force: true` skips that cache for one request, which is what the refresh button sends.
- The repository rack shows a language-coloured edge, stars, forks, relative push time and topics, filters locally, and appends another page on `Load more`. The repository the active project is a checkout of carries a `current` badge, read from `.git/config`'s origin remote rather than by spawning git.
- The detail header answers "what of mine is not on GitHub yet" with two numbers instead of one: commits on HEAD that no remote contains, and files with uncommitted work. The first alone is 0 for an afternoon of edits that were never committed, which made the strip claim "in sync" over twelve modified files.
- Files browse as a tree with breadcrumbs. Text renders with the transcript's own highlighter, binaries get a placeholder card, and anything past 1 MB says so instead of failing. Pull requests and commits both expand in place into per-file diffs; the commit listing endpoint carries neither stats nor patches, so a row's `+/-` exists only after the click that asked for it. Both mark the result as partial when GitHub omits a patch or the file list hits its cap.
- Any file, issue or pull request can be handed to the conversation. The Ask button writes `@pebble-file: <path>` when the file belongs to the project's own repository and a GitHub URL otherwise, because a local path the agent cannot read is worse than no reference at all.
- A 52 by 7 commit heat strip at 4px cells, with level thresholds absolute rather than scaled to the repository's own maximum so a quiet repository looks quiet. GitHub answers 202 the first time this table is requested for a repository, so `pending` is passed through rather than drawn as "no commits", and the client retries twice.
- Panel scrollbars take the 4px treatment the reasoning block already used. The first pass set `scrollbar-width: thin`, which makes Chromium drop every `::-webkit-scrollbar` rule and paint its own grey bar, so the custom width could not take effect until that was removed.

## 1.1.9

- Each row in the pricing table gains a `ctx` field for the model's context window, stored as `context_limit` and read ahead of the name-based heuristics, so a model that matches no keyword is no longer measured against the 128K default. Subscription models belong in the table as well: enter the model name and its window, leave the rates empty, and the row stays unpriced. Windows are keyed by model name, so a model already listed needs no second entry.
- Cached prompt tokens are now read by one function on both the billing and the unpriced path. Billing had read only DeepSeek's private `prompt_cache_hit_tokens`, so a priced model behind an OpenAI-compatible gateway that reports `prompt_tokens_details.cached_tokens` was charged the full input rate for its cached prompt and showed a 0% hit rate. Values are floored at zero and clamped to the prompt size.
- The context pane splits the window across four estimated parts instead of three plus a remainder. The gateway now estimates the conversation itself and the pane scales all four by the measured `prompt_tokens`, so tokenizer differences are shared rather than charged entirely to the conversation. The system message is skipped in that estimate because the base prompt already counts it.
- The `tool tokens this turn` list now reports what each tool's output cost, largest first, instead of names alone. Five rows stay visible and the rest fold behind a counter, so a long turn cannot push the rest of the pane off screen. Those tokens are detail, not a fifth part of the split: they are already inside the conversation segment.

## 1.1.8

- The MCP panel no longer sits on "idle" after a cold start. The backend was already pushing `mcp.state_changed` as each server connected, but the frontend had no branch for that event and dropped it, so the rack kept whatever a `mcp.list` answered before the servers were up. The event now triggers a re-read, coalesced over 250 ms so a burst of six servers costs one request.

## 1.1.7

- The MCP panel no longer asks for the same approval on every launch of a packaged build. The bundled `.mcp.json` is unpacked into a fresh `_MEIxxxx` temp directory at each start, so a fingerprint bound to that path could never match twice and the banner came back every time. A file under the bundle root is now treated as part of the program and loads without a prompt, while every other project-level `.mcp.json` keeps the content-fingerprint gate.
- Stale MCP approvals are pruned at startup. Each packaged launch used to add one temp-path fingerprint to `mcp_trusted.json`, and a removed project left its entry behind; left alone they fill the 200-entry cap and push out approvals for projects that still exist. The store is now cleaned once per process — onefile temp entries, duplicates and entries whose directory is gone are dropped, and a project on an unmounted drive keeps its approval.

## 1.1.6

- Links in the transcript are clickable. An address written as `[label](url)` or pasted bare turns into a themed anchor, and a click hands it to the OS default browser through a new `system.open_url` RPC instead of navigating the app window. Only `http` and `https` ever reach the shell — `file:`, `javascript:` and `data:` stay plain text, because the link text comes from model output. The address stops where the ASCII text stops, so a Chinese sentence keeps its `。` and `，` outside the href and `参考https://x` is detected without a space in front of it.
- Copy and Delete on a user message work again. Sending a prompt drew a `pending-N` row whose buttons carried that id inside the markup; when the server confirmed the message the row adopted the stored id but the markup kept the old one, so the click handler looked up a row that no longer answered to that name and returned silently. The markup is rewritten with the adopted id now, and the branch that draws a row for a prompt this client never queued emits the buttons at all.
- Copy reports every outcome. An empty row says `Nothing to copy`, a refused clipboard write retries through a scratch textarea, and that fallback checks whether the copy actually happened instead of printing `Copied` over a refusal.

## 1.1.5

- The MCP panel stopped putting a token field on every server. Only a server whose env carries a credential gets one now, and it writes into the variable that server actually reads (`GITHUB_PERSONAL_ACCESS_TOKEN`); before this every entry showed "paste token…" and the secret went to a fixed `MCP_TOKEN` key that github never looks at.
- A server that is configured but cannot start now says what it needs. `mcp.list` reports `ready`, `missing`, `requires_token` and `token_env` per server, plus an `available` list drawn from `mcp_install.json`; an `npx` server on a machine without Node, a `uvx` server without uv, and `codebase-memory` still pointing at `REPLACE_WITH_...` all show `needs Node.js 18+` and an Install button instead of looking broken. `mcp.install_server` handles npx and uvx entries now, not just download-type ones.
- Saving a token no longer floods the approval queue. Both MCP RPCs used the bundled `.mcp.json` as their base when no user file existed, so the first secret saved on a fresh install copied all six bundled servers into `~/.pebble/.mcp.json` and approved only the edited one; the other five appeared as "wants to run" banners. Each write now touches a single entry.
- The command palette is built from the stores now instead of static markup. It used to hold fourteen hand-written rows, four of which only fired a "Command ran" toast because they carried no handler, and three subtitles with numbers typed once ("14 entries", "3 installed · 2 running", "5 sessions"). Session rows come from the real list, counts from `ledger.total` and `mcp.servers`, `Switch session` is gone because the sessions group already lists the same rows, and `Model & agents` opens the right dock's LLM tab — `ModelPanel.vue` was a hardcoded prototype (claude-sonnet/opus/haiku, two invented agents, an Apply button that only fired a toast) while `LlmPane.vue` already renders the real provider stack.
- The Files pane no longer opens on another project's files. It seeded four changes with invented `+/-` counts and two whitelist paths from the author's machine, and a session that edited nothing kept showing them; both are gone now, and `files.state` separates an untouched session from a refused read. The whitelist sheet gained Edit and Remove, an `invalid entries` section for paths the gateway refuses to save, and a reason for every refusal (blank, duplicate, not connected, five-root ceiling) — the old Add silently returned false for all four.

## 1.1.4

- Skill media is trimmed, not the skills. The huashu-design examples that made the package heavy are gone: six background music tracks and 24 pre-rendered showcase screenshots. All 24 showcase HTML files stay, so the style gallery still works, and the skill's instructions now open those HTML files instead of pointing at images that no longer ship. Every skill still loads and behaves exactly as before, the install is simply much smaller.
- `read_pdf` is removed. A coding agent has no use for it, and the engine behind it (PyMuPDF) would have cost roughly 66 MB, none of which ever reached the shipped build. Users who need PDF content have better tools.
- Uploading a PDF is unaffected. A PDF dropped into the conversation is still read through `pypdf`, a separate library; it now appears in `requirements-optional.txt`, where it had been missing all along.
- Also out of the bundle: numpy and sounddevice (27.8 MB, both unreachable once OCR was removed) and the project's own knowledge base (0.31 MB). With the trimmed skill media the sidecar loses about 57 MB uncompressed.
- `grep` now carries its own ripgrep. The tool shells out to `rg`, and the packaged app depended on the user having it on PATH, which almost nobody does; `vendor/ripgrep/rg.exe` (4 MB) ships in the bundle and `_resolve_rg()` only falls back to PATH when that copy is missing.
- `glob` was broken for any pattern carrying a directory. It compared `fnmatch` against the bare file name, so `knowledgesource/*.md` returned nothing; matching is now segment by segment, `*` staying inside one segment and `**` spanning any depth, while `*.py` still searches every depth as before.

## 1.1.3

- The bundled skill set drops from 120 to 50. Kept are the skills the agent's own instructions depend on and the ones most users actually reach for: the CKB workflow, the design and OfficeCLI document chain, and the HyperFrames video pipeline. The rest were written for the author's own workflows and no longer ship.
- Anything missing installs on demand: ask the agent to add the skill you want and it writes `~/.pebble/skills/<name>/SKILL.md`, which loads like a bundled one and shadows a bundled skill of the same name.

## 1.1.2

- Compaction no longer folds an empty summary. When the model answers with an empty body, the retry's answer is kept instead of being discarded, and a summary that carries headings but no real content is rejected rather than stored as a successful compaction.
- Compaction gained a fallback chain: model, one strict retry, a reformat of whatever came back, then a rule-based summary built from the newest user turns. If none of them carries usable text the operation reports failure and writes nothing, so the session stays intact and can be retried.
- Headings are fixed English (`Task / Status / Decisions / Todo / Clues`) while the section bodies follow the conversation's language, decided in code from the user messages rather than left to the model.
- Tool results now reach the summary at all. The gateway forwarded only the call arguments and dropped the returned output, so tool-heavy sessions summarised into nothing; arguments and results are both forwarded now, along with the names needed to tell a read from a shell run.
- Tool rows are graded by family: reads are cut to 200 characters, edits to 400, while commands and every failed call keep their full output, because a stack trace exists nowhere else.
- Compaction keeps one whole turn instead of the newest N messages: from the last user message through every reply and tool call it produced, capped at twenty rows. On a tool-heavy turn the old rule kept two shell echoes.
- Summary budgets are much larger: input 700K tokens, output 250K. A three-hundred-thousand-token session that used to be trimmed to thirty now goes in whole.
- Folded messages are backed up to the project's history file. The session id and project path were previously dropped, so no backup was ever written.
- `web_search` uses DuckDuckGo's html results and falls back to Bing pinned to the US market, replacing the localized Bing endpoint. Google is not in the chain: its static endpoint answers a JavaScript redirect shell rather than results. The tool now asks for English keywords, since localized sources return markedly weaker results for technical queries.

## 1.1.1

- Session switcher: the five seeded prototype conversations are gone. The list starts empty and the gateway's `session.list` answer replaces it, so a fresh project no longer shows clickable sessions that do not exist.
- A failed `session.list` and an empty one are now handled differently: a failure leaves the panel untouched, while an empty answer clears the rows before a new session is created.
- An empty panel says which empty it is: still loading, could not read, or no sessions yet.
- Deleting a session asks for confirmation in the shared sheet. A refused delete puts the row back and shows the gateway's reason, and an offline delete is refused instead of reported as success.
- The row's More button opens the conversation menu only; the leftover prototype toast that fired alongside it is gone.
- Search filters through Vue state instead of inline `display`, so it survives a list re-render and is cleared when the project changes.
- Export falls back to the gateway's markdown when it cannot write its own file, instead of downloading a header-only stub.
- A reconnect re-reads the session list instead of trusting the one loaded at startup.
- Experience ledger: the five seeded demo entries and the hardcoded total are gone. The list starts empty, `memory.list` replaces it, and the panel says loading, could not read or no entries yet instead of rendering all three as an empty list.
- The detail pane edits now: the statement is a textarea, confidence is a slider, and Save works on a draft. It reports success or the gateway's refusal, and Delete asks for confirmation first.
- Agent notes: switching agent, scope or tab asks before discarding unsaved text. A slow read can no longer land on the wrong agent, and a failed read keeps the draft and says so instead of looking like an empty note.
- Clear asks for confirmation, and Save/Clear report success or refusal instead of leaving the button silent.
- An agent that disappears from the list is no longer left selected, and Save/Clear stay disabled until an agent is chosen.
- New entry reports a refused save, and the footer shows what is on screen versus what is stored instead of a hardcoded "synced".
- Usage pane: saving the pricing table reports the gateway's own verdict. A rejected table used to read "saved" while the file on disk was untouched; the reason now stays on screen until the next attempt.
- A period with no rates yet starts every cell at zero, so editing a single price on a freshly opened peak or offpeak tab can actually be saved.
- Today / 7 days / 30 days keep updating when the current session cannot be read, instead of freezing on their last numbers.
- Model names are editable in the table and a duplicate is refused; removing a stored model asks first; unsaved edits are marked and Save is disabled until something changes.
- A pricing table that finishes loading while the editor holds unsaved work asks whether to use the stored table or keep the edits.

## 1.1.0

- Project panel: the file tree now lists the active project instead of the app's install folder, and says whether it is loading, empty or refused instead of drawing a blank list.
- `projects.json` is written atomically with a `.bak` copy. An unreadable registry is kept as `projects.json.corrupt` and reported in the panel rather than shown as "no projects"; adding or removing a project is refused while it is corrupt.
- Empty paths no longer resolve to the sidecar's working directory, so adding a project, adopting sessions or starting a session can no longer point the tools at the install folder.
- Switching projects is refused while a reply is running, including a turn started by another client, and a failed switch rolls the active project back instead of reporting success.
- The panel has a single owner again: the leftover prototype handlers that toasted "switched" without calling the gateway are gone, the popover closes after a pick, and refused add/remove/switch operations say so.
- Adding a project opens the path the gateway actually stored, removing one asks first, and adopt reports how many sessions moved.
- Sessions stored under an older spelling of the project path (separators, trailing slash, case) are visible again instead of vanishing from the list.
- One shared confirmation sheet replaces `window.confirm` for provider deletion.
- Removed the dead `Manage` button in the project panel; the session list's `Manage` now reads `Projects`.

## 1.0.9

- Fixed the add-provider crash loop; a failing RPC now returns an error without closing the WebSocket.
- Fixed provider/model routing for duplicate model ids, per-agent bindings, and draft providers; drafts activate only with a base URL and at least one model.
- Deleting a provider or its last model now repairs the agent model instead of sending a stale name.
- Invalid provider operations now fail; base URLs and request-shaping fields are normalised and validated.
- Provider and agent configs are written atomically with a `.bak` copy; a corrupt user config no longer falls back to bundled sample providers.
- LLM pane: draft/active/no-key states, per-provider settings, Enter/blur model entry, auto-activation, delete confirmation, and dirty-edit preservation.
- Unknown provider fields and agent settings survive saves; agent selection persists; the reply model label follows the actual model.

## 1.0.8

- Fixed the update sheet opening above the window. It was mounted inside the title bar, and the bar's blur effect made the overlay size itself against that 78px strip instead of the window, so the notes were cut off at the top and could not be read.
- Carries what 1.0.7 shipped, since that release's own notes were unreadable because of the bug above: the LLM pane can add and switch providers from the panel (the provider grid ends with a `new provider` card, and clicking a card makes it the active endpoint; before this, adding one meant editing `llm_providers.json` by hand), and the pairing sheet is marked unavailable instead of showing a QR code and a code button for a mobile companion that is not part of this build.

## 1.0.7

- The LLM pane can add and switch providers from the panel now. The provider grid ends with a `new provider` card, and clicking a card makes it the active endpoint. Before this, adding one meant editing `llm_providers.json` by hand, and clicking a card only changed its outline.
- The pairing sheet is marked unavailable. It still showed a QR code and a code button for a mobile companion that is not part of this build; the sheet now carries a notice and the `New code` button is gone.

## 1.0.6
- Optimize the experience and make the titles in the side menu bar more readable. The "max toks" option that was not useful in the LLM menu has been removed. The new update notification function has been added. After clicking the "Update" button later, an update notice will appear, which will help you understand the situation.

## 1.0.5

- User skills: drop a `SKILL.md` into `~/.pebble/skills` and it shows up next to
  the built-in ones. A user skill with the same name overrides the built-in copy,
  so you can take one apart, adjust it, and keep it across updates.
- Custom MCP servers: the agent can write `~/.pebble/.mcp.json`. Every entry
  waits for your approval in the MCP panel before it is launched, and editing an
  entry sends it back to waiting so the approved text is always the text that
  runs. Removing an entry disconnects it straight away instead of leaving the
  process on the rack until the next restart.
- MCP tools whose names contain a hyphen (`get-sum`) now dispatch correctly.
  Before this, only the hyphen-free tools of a server could be called.
- Section headings in the right dock are larger and drawn in the primary ink, so
  they read as headings instead of disabled text.
- Removed the `max tok` slider. It never reached the API, so answer length is
  unchanged: the provider's own default applies, which is what was happening
  already.
- Token shares in Usage show two decimals instead of rounding to a whole percent.
- The version badge in the top left follows the build version instead of a
  hardcoded label.

