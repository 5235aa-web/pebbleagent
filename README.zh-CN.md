<div align="center">

<img src="assets/logo.png" alt="PEBBLE-AGENT" width="720">

<p>
  <a href="README.md">English</a> &nbsp;|&nbsp; <strong>简体中文</strong>
</p>

**轻量、可扩展的桌面端 AI Agent，内置丰富工具体系、Skills、MCP 服务器、可自维护的代码知识库（CKB）以及跨会话经验记忆。**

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
  <a href="https://github.com/5235aa-web/pebbleagent/releases/latest"><strong>下载 Windows 安装包（内置后端，开箱即用）</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#快速开始">快速开始</a>
  &nbsp;&middot;&nbsp;
  <a href="#方案二从源码运行-web-uiwindows--macos">macOS Web UI</a>
</p>

</div>

> **平台支持情况：**
> - **Windows 10/11 (64 位)：** 完整支持 **Tauri 2 桌面客户端**（推荐直接从 [Releases](https://github.com/5235aa-web/pebbleagent/releases/latest) 安装使用）以及源码 Web UI 模式。
> - **macOS：** 已在 **Web UI 模式**下验证稳定运行（`start_backend.sh` + Vite 前端）。由于 sidecar 进程托管依赖 Win32 API，桌面壳打包目前仅支持 Windows。
> - **Linux：** 采用相同的 Python + Node Web UI 工作流（暂未实测）。

---

## 更新日志

**当前版本：`v1.5.2`** — 完整发布说明请见 [CHANGELOG.md](CHANGELOG.md)。

`v1.5.2` 全面扩展了代码阅读编辑、多语言语义诊断、子代理协作与长驻进程托管能力：文件读取支持可选行号、文本编码自动识别与本地图片查看，编辑支持单文件原子批量修改并保留原编码与换行符；语言服务（LSP）按项目与语言隔离扩展至 TypeScript/JavaScript、Rust、Go、C/C++ 与 Python，并开放按需诊断查询；新增只读 Explore 与 Code Review 子代理及专属活动视窗、子代理模型选择器、独立中断/历史清理与用量统计；同时为 PowerShell 补齐了会话级后台进程托管，支持启动 dev server/监听任务、读取增量日志、发送标准输入与终止进程树。

<details>
<summary>历史版本摘要（<code>v1.5.1</code> &middot; <code>v1.5.0</code> &middot; <code>v1.4.9</code> &middot; <code>v1.4.8</code>）</summary>

- **`v1.5.1`**：增强了与 OpenCode Go 及严格校验的 OpenAI Responses 网关的兼容性，确保实时对话与历史恢复中的工具参数始终为合法 JSON，修复 `effort_only` 模式下自动生成会话标题返回空内容的问题，并新增 `delta.reasoning` 流式思考字段兼容。

- **`v1.5.0`**：为右侧 Notes 面板的 **User Note** 与 **Personal Notebook** 启用了无闪烁原位直接编辑（随文本内容自动撑高，点击外部即自动保存），并修复了自动化或命令行模式下快速审批权限时偶发超时的问题。
- **`v1.4.9`**：修复了收起右侧栏时内置浏览器窗口错位的问题，并恢复了边缘/角落拖拽缩放与更大尺寸上限；增大了命令输出抽屉高度并合并为单一滚动视图；精简了 Code Agent 的指令与内置工具，让编码过程更干净准确。
- **`v1.4.8`**：修复了外部 MCP 会话未传 `cwd` 时重启后在侧边栏不可见的问题，并在 Windows 安装与卸载钩子中加入了升级前自动结束 `pebble.exe` 进程的处理。

</details>

---

## 核心特性

- **代码知识库（CKB）：** 自动将项目代码索引为分章节的知识库，对照源码持续校验真伪，并在项目演进过程中同步维护。
- **外部 Agent 联动编排（CLI & MCP Server）：** 自带轻量级独立 `pebble.exe`（约 517 KB），方便其他 AI 客户端（Claude Desktop、Claude Code、DSH、Codex、Antigravity 等）、脚本及自动化流程直接指挥 Pebble Agent 干活。同时支持命令行模式（`pebble run --cwd ... --permission-mode read-only|auto --json|--stream-json`、`daemon`、`sessions`、`path-install`）与标准 MCP stdio 服务模式（`pebble mcp`），内置 7 个自描述工具（`pebble_run_task`、`pebble_status`、`pebble_list_agents`、`pebble_list_models`、`pebble_list_sessions`、`pebble_get_session`、`pebble_interrupt_session`）——桌面端开启时自动接入同一实例实现 UI 实时可见与内置浏览器共享，桌面端关闭时自动无头拉起后端。
- **跨会话经验账本：** 工作过程中你给出的纠正、约束与偏好会作为带证据支撑的条目沉淀到本地 SQLite 账本中。后续回合基于全文相关性、工具与路径上下文自动召回，过期或被推翻的条目会自动退场。整个捕获与召回流程由规则驱动，不额外消耗模型调用。
- **文件快照与一键回滚：** 每次写入前自动创建快照；按文件追踪变更差异，支持单文件回滚或整组修改回退——甚至支持对回滚操作本身进行撤销。
- **权限与防篡改审计系统：** 提供三种权限模式（manual、auto、read-only）、基于 `tool:pattern` 的规则集、路径白名单、失效关闭（fail-closed）校验，以及针对敏感操作的链式校验和防篡改审计日志。
- **Skills 与 MCP 服务器：** 内置两个按需加载的核心技能（`ckb` 与 `frontend-design`）；支持安装与管理 stdio、SSE、HTTP 和 WebSocket 协议的 MCP 服务器，提供 sha256 校验与项目级授权审批。应用安装后无需重新编译即可自由扩展，也不用手动改配置文件：直接让 Agent 帮你新增 Skill 或 MCP 服务器，它会自动写入 `~/.pebble/skills/<name>/SKILL.md` 或 `~/.pebble/.mcp.json`；同名用户 Skill 可覆盖内置版本，新添加的 MCP 条目会在面板中等待你确认后才允许启动。
- **实时费用统计：** 支持按模型配置阶梯定价（含中国法定节假日峰谷计费）与缓存命中计费，按会话实时结算展示。
- **HTML 实时预览与批注闭环：** 生成的 HTML 页面直接在沙盒预览窗中渲染；点击页面任意元素即可留下修改意见，Agent 会读取你的批注持续迭代优化。
- **全过程透明的流式对话：** 推理思考、工具调用、文件变更与执行结果以分步时间线方式完整展开，告别黑盒运行。
- **全界面自定义主题：** 任选一种主题色，整个界面的调色板会即时完成统一自适应。
- **桌面级体验外壳：** 无边框 Tauri 2 桌面窗口、WebSocket JSON-RPC 2.0 通信协议，以及作为 sidecar 打包集成的独立 Python 后端。

## 界面截图

<p>
  <img src="assets/png1.png" alt="PebbleAgent 桌面界面" width="1000">
</p>

<p>
  <img src="assets/png2.png" alt="PebbleAgent 对话视图" width="1000">
</p>

<p>
  <img src="assets/png3.png" alt="PebbleAgent 当前版本界面" width="1000">
</p>

<p>
  <img src="assets/png4.png" alt="PebbleAgent 当前版本界面" width="1000">
</p>

## 系统架构

```mermaid
flowchart LR
    UI["Vue 3 + Pinia<br/>(Tauri 2 webview)"] -->|"WebSocket · JSON-RPC 2.0"| GW["Python 网关"]
    GW --> AG["Agent 核心"]
    AG --> TL["工具系统"]
    AG --> MCP["MCP 服务器"]
    AG --> LLM["LLM 供应商"]
    GW --> DB[("SQLite")]
```

## 快速开始

### 方案一：Windows 桌面安装包（推荐）

在 Windows 上最快上手的方式——**无需提前安装 Python、Node.js 或 Rust**，Python 后端已随安装包内置：

1. 前往 [**Releases**](https://github.com/5235aa-web/pebbleagent/releases/latest) 下载最新的 Windows 安装包（`.exe`）。
2. 运行安装程序 *（若 Windows SmartScreen 对未签名包弹出提示，点击 **更多信息 → 仍要运行**）* 并启动 **PebbleAgent**。
3. 在应用内打开 **Settings** 配置你的大模型供应商与 API Key（或直接编辑 `%USERPROFILE%\.pebble\llm_providers.json`），选择一个项目目录即可开始对话。

*（注：仅当后续需要安装基于 `npx` 的 MCP 服务器时，才需要本地具备 Node.js 环境。）*

---

### 方案二：从源码运行 Web UI（Windows & macOS）

#### 环境要求

- **Python** 3.11+
- **Node.js** 18+（用于运行 Vue 前端及可选的 `npx` 类 MCP 服务器）

#### 1. 克隆仓库并安装依赖

```bash
git clone https://github.com/5235aa-web/pebbleagent.git
cd pebbleagent

pip install -r requirements.txt

cd frontend
npm install
cd ..
```

`requirements.txt` 已包含启动后端与日常对话所需的全部核心依赖。如需 PDF 附件解析（`pypdf`）、CPU/内存监控（`psutil`）或可选的 Playwright 浏览器自动化等扩展能力，可按需安装：

```bash
pip install -r requirements-optional.txt
```

#### 2. 启动后端 + Web UI

**Windows（一键启动脚本）：**

```bat
start_gui.bat
```

该脚本会同时启动 Python 后端（`ws://127.0.0.1:19876`）和 Vite 开发服务器（`http://localhost:5180`）。

**macOS（已验证的 Web UI 方式——分两个终端运行）：**

终端 1（启动 Python 后端）：

```bash
chmod +x start_backend.sh
./start_backend.sh
```

终端 2（启动 Vite Web UI）：

```bash
cd frontend
npm run dev
```

随后在浏览器打开 **http://localhost:5180** 即可。开发服务器会自动注入网关鉴权令牌，无需额外手动配置。在 macOS 下工具集会自动隐藏 `powershell`，由 `execute_code`（`language="bash"`）接管 Shell 执行。

---

### 方案三：桌面端开发调试与安装包构建（仅限 Windows）

<details>
<summary><strong>开发者指引：以 dev 模式启动 Tauri 或从源码构建 Windows NSIS 安装包</strong></summary>

> 需要本地安装 **Rust** 工具链。由于 `frontend/src-tauri/src/lib.rs` 中的 sidecar 进程管理依赖 Win32 API，桌面壳仅支持在 Windows 下编译构建。

在开发模式下启动 Tauri 桌面壳时，请先启动 Python 后端（`start_backend.bat`），再执行：

```bash
cd frontend
npx tauri dev
```

打包独立的 Windows 安装包步骤：

1. 使用 PyInstaller 打包 Python 后端：

```bash
pyinstaller pebble-backend.spec
```

2. 将后端可执行文件按 Windows 目标三元组名称拷贝到 Tauri binaries 目录：

```bat
copy dist\pebble-backend.exe frontend\src-tauri\binaries\pebble-backend-x86_64-pc-windows-msvc.exe
```

3. 构建 Tauri 应用与安装包：

```bash
cd frontend
npx tauri build
```

</details>

## 配置说明

所有运行时数据默认保存在 `~/.pebble/` 目录下（Windows 下为 `%USERPROFILE%\.pebble\`；可通过设置 `PEBBLE_HOME` 环境变量覆盖路径）：

- **LLM 供应商（`llm_providers.json`）** — 配置模型供应商、API Key、可用模型及推理强度等，也可在应用内设置面板直接可视化修改。
- **Skills（`~/.pebble/skills/<name>/SKILL.md`）** — 内置核心 Skill 随应用打包；直接让 Agent 添加新 Skill 会写入用户目录，同名 Skill 会覆盖内置版本。
- **MCP 服务器（`~/.pebble/.mcp.json`）** — MCP 面板负责安装与启停管理，凭证及路径均保存在该文件中；让 Agent 写入新配置后，会在面板中等待你手动批准后才会运行。
- **权限与白名单** — 权限模式与 `tool:pattern` 规则保存在 `permission_rules.json`；额外路径白名单保存在 `path_whitelist.json`。
- **模型计费与节假日** — 各模型按百万 Token 单价（含峰谷时段）保存在 `model_pricing.json`；节假日日历数据保存在 `cn_holidays.json`。

## 目录结构

```
gateway/          Python WebSocket 网关（JSON-RPC、会话、权限与文件接口）
agent_core/       Agent 核心引擎（流式对话、内置工具、工具编排、经验账本、快照）
cli/              轻量级独立 Rust Console CLI 与 MCP stdio 服务端（pebble.exe）
skills/           内置 Skills（ckb、frontend-design）
frontend/         Orbit 前端界面（Vue 3）与 Tauri 2 桌面端外壳
tests/            独立自动化测试套件（python tests/run_all.py）
```

## 测试

`tests/` 目录下的所有测试脚本均可脱离测试框架独立执行，失败时返回非零退出码：

```bash
python tests/run_all.py    # Python 测试套件（工具策略、上下文压缩、计费、CLI/MCP 等）
node tests/run_all.mjs     # 前端 JS 测试套件（消息折叠、WS 断线恢复、UI 公式等）
```

仓库根目录还包含 3 个计费/节假日专项回归脚本（`peb_check_*.py`）。每次代码推送都会在 CI 中自动执行上述全部测试，以及 `compileall` 语法检查和 `vue-tsc` 类型检查（见 `.github/workflows/checks.yml`）。

## 开源协议

基于 [GNU Affero General Public License v3.0](LICENSE) 协议开源。
