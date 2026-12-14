"""
Tool Definitions - 工具定义

提供完整的 OpenAI 格式工具定义
支持 MCP 工具动态合并
"""

from typing import List, Dict, Any
import logging
import sys

logger = logging.getLogger(__name__)

# Tools that only exist on one platform. They are dropped from the schema on any
# other platform, so the model never sees a tool it has no way to call.
_PLATFORM_ONLY = {"powershell": "win32"}

# Tools whose schema is injected only when their runtime dependency is present.
_CONDITIONAL_TOOLS = {"lsp"}


def _is_lsp_schema_enabled() -> bool:
    try:
        from .lsp_client import is_lsp_available
        return is_lsp_available()
    except Exception:
        return False


def _drop_platform_only(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove the tools that cannot run on the current platform or lack runtime support."""
    blocked = {name for name, plat in _PLATFORM_ONLY.items() if plat != sys.platform}
    if not _is_lsp_schema_enabled():
        blocked.add("lsp")
    if not blocked:
        return tools
    return [t for t in tools if t.get("function", {}).get("name") not in blocked]


def get_tools_definition() -> List[Dict[str, Any]]:
    """
    获取 OpenAI 格式的工具定义
    
    Returns:
        工具定义列表
    """
    tools = [
        # ==================== 代码执行 ====================
        {
            "type": "function",
            "function": {
                "name": "execute_code",
                "description": "Run Python (or JavaScript / bash) code and return the result; multi-line blocks are supported. The whole output is read back into the context, so do not use it for jobs that print a lot: write the result to a file and read it back instead.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "code": {
                            "type": "string",
                            "description": "Code to execute"
                        },
                        "language": {
                            "type": "string",
                            "description": "Language of the snippet",
                            "enum": ["python", "javascript", "bash"],
                            "default": "python"
                        }
                    },
                    "required": ["code"]
                }
            }
        },
        # ==================== 文件操作 ====================
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": (
                    "Read file contents. Supports text/code/config files (auto-detects UTF-8/BOM/GBK/UTF-16; "
                    "prefixes lines with 1-based `LINE|content` by default for exact citations and lsp calls) "
                    "and common local images (png/jpg/jpeg/gif/webp/bmp, attached for visual inspection). "
                    "Use start_line/end_line for large files."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "File path (absolute or relative)"
                        },
                        "start_line": {
                            "type": "integer",
                            "description": "Start line number (1-based, optional)"
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "End line number (1-based, optional)"
                        },
                        "show_line_numbers": {
                            "type": "boolean",
                            "description": "Prefix each line with 1-based `LINE|content` (default true)",
                            "default": True
                        }
                    },
                    "required": ["file_path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "write_file",
                "description": "Write content to a file, creating it if it does not exist.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "File path"
                        },
                        "content": {
                            "type": "string",
                            "description": "Content to write"
                        },
                        "mode": {
                            "type": "string",
                            "description": "Write mode",
                            "enum": ["write", "append"],
                            "default": "write"
                        }
                    },
                    "required": ["file_path", "content"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "edit_file",
                "description": (
                    "Edit an existing file while preserving its original encoding (UTF-8/BOM/GBK/UTF-16) and line endings (CRLF/LF). Modes:\n"
                    "1. [Preferred for multiple edits] Atomic batch edits (`edits` array): apply multiple edits to one file together; rolls back all if any fails.\n"
                    "2. [Preferred for single edit] Search/replace block (`search_block` + `replace_block`): provide target snippet with 1-3 surrounding context lines for fuzzy unique matching.\n"
                    "3. [Exact replacement] String match (`old_string` + `new_string`): exact match; `old_string` must be unique (or set `replace_all=true`).\n\n"
                    "Read the file with `read_file` first and copy code after the `LINE|` prefix (excluding line number and `|`). Use `write_file` for new files."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "File path (absolute or relative to project root)"
                        },
                        "edits": {
                            "type": "array",
                            "description": "Atomic batch edits for one file (do not combine with top-level search_block/old_string). Each item takes search_block/replace_block or old_string/new_string/replace_all.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "search_block": {
                                        "type": "string",
                                        "description": "Code snippet to replace with 1-3 lines of surrounding context"
                                    },
                                    "replace_block": {
                                        "type": "string",
                                        "description": "Replacement code snippet"
                                    },
                                    "old_string": {
                                        "type": "string",
                                        "description": "Exact text to replace"
                                    },
                                    "new_string": {
                                        "type": "string",
                                        "description": "Replacement text"
                                    },
                                    "replace_all": {
                                        "type": "boolean",
                                        "description": "Replace all matches (default false)",
                                        "default": False
                                    }
                                }
                            }
                        },
                        "search_block": {
                            "type": "string",
                            "description": "Code snippet to replace with 1-3 surrounding context lines for unique matching"
                        },
                        "replace_block": {
                            "type": "string",
                            "description": "Replacement code snippet (keep matching indentation; pass empty string or context-only to delete)"
                        },
                        "old_string": {
                            "type": "string",
                            "description": "Exact text to replace (must be unique in file, or add context / set replace_all=true)"
                        },
                        "new_string": {
                            "type": "string",
                            "description": "Replacement text (empty string to delete)"
                        },
                        "replace_all": {
                            "type": "boolean",
                            "description": "Replace all matching occurrences of old_string (default false)",
                            "default": False
                        }
                    },
                    "required": ["file_path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "delete_file",
                "description": "Delete a file or directory.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path to the file or directory to delete"
                        },
                        "recursive": {
                            "type": "boolean",
                            "description": "Recursively delete directory contents",
                            "default": False
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "move_file",
                "description": "Move or rename a file or directory.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "Source path"
                        },
                        "destination": {
                            "type": "string",
                            "description": "Destination path"
                        }
                    },
                    "required": ["source", "destination"]
                }
            }
        },
        # ==================== 搜索 ====================
        {
            "type": "function",
            "function": {
                "name": "grep",
                "description": (
                    "Search file contents (powered by ripgrep, with Python fallback). Read-only and concurrency-safe. "
                    "Uses smart-case by default, respects .gitignore, and skips hidden directories unless explicitly targeted."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {
                            "type": "string",
                            "description": "Search pattern (regex by default; set fixed_strings=true for literal symbols like () [] . $ \\)"
                        },
                        "path": {
                            "type": "string",
                            "description": "File or directory to search (defaults to project root)"
                        },
                        "glob": {
                            "type": "string",
                            "description": "File filter glob (e.g. *.py, src/**/*.ts, *.{ts,vue}, or *.ts,*.vue)"
                        },
                        "output_mode": {
                            "type": "string",
                            "description": "Output mode",
                            "enum": ["files_with_matches", "content", "count"],
                            "default": "files_with_matches"
                        },
                        "fixed_strings": {
                            "type": "boolean",
                            "description": "Literal string match instead of regex (like rg -F)",
                            "default": False
                        },
                        "-i": {
                            "type": "boolean",
                            "description": "Force case-insensitive search (uses smart-case when false)",
                            "default": False
                        },
                        "-n": {
                            "type": "boolean",
                            "description": "Show line numbers",
                            "default": True
                        },
                        "-A": {
                            "type": "integer",
                            "description": "Lines of trailing context after each match"
                        },
                        "-B": {
                            "type": "integer",
                            "description": "Lines of leading context before each match"
                        },
                        "-C": {
                            "type": "integer",
                            "description": "Lines of context before and after each match"
                        },
                        "type": {
                            "type": "string",
                            "description": "File type filter (e.g. py, ts, js, vue, rust, md)"
                        },
                        "include_hidden": {
                            "type": "boolean",
                            "description": "Include hidden files and directories (e.g. .github, .env)",
                            "default": False
                        },
                        "no_ignore": {
                            "type": "boolean",
                            "description": "Ignore .gitignore/.ignore rules",
                            "default": False
                        },
                        "multiline": {
                            "type": "boolean",
                            "description": "Allow multiline regex matches",
                            "default": False
                        },
                        "head_limit": {
                            "type": "integer",
                            "description": "Max results to return (0 for unlimited)",
                            "default": 250
                        }
                    },
                    "required": ["pattern"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "glob",
                "description": "Find files matching a glob pattern. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {
                            "type": "string",
                            "description": "Glob pattern (e.g. **/*.py)"
                        },
                        "path": {
                            "type": "string",
                            "description": "Search root directory"
                        }
                    },
                    "required": ["pattern"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "ls",
                "description": "List directory contents. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Directory path"
                        },
                        "ignore": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Glob patterns to ignore"
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        # ==================== Git 操作 ====================
        {
            "type": "function",
            "function": {
                "name": "git_status",
                "description": "Get Git working tree status. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "repo_path": {
                            "type": "string",
                            "description": "Repository path",
                            "default": "."
                        }
                    },
                    "required": []
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "git_log",
                "description": "Get recent Git commit log. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "repo_path": {
                            "type": "string",
                            "description": "Repository path",
                            "default": "."
                        },
                        "count": {
                            "type": "integer",
                            "description": "Number of commits",
                            "default": 10
                        }
                    },
                    "required": []
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "git_diff",
                "description": "Get Git diff. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "repo_path": {
                            "type": "string",
                            "description": "Repository path",
                            "default": "."
                        },
                        "target": {
                            "type": "string",
                            "description": "Diff target (commit, branch, or ref)"
                        }
                    },
                    "required": []
                }
            }
        },
        # ==================== 网络操作 ====================
        {
            "type": "function",
            "function": {
                "name": "fetch_url",
                "description": "Fetch web page content via plain HTTP (does not execute JS; use browser(action=\"navigate\") when JS rendering or interaction is needed).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "URL starting with http:// or https://"
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["auto", "text", "raw"],
                            "description": "auto (strip HTML tags by Content-Type, keep others raw), text (always strip tags), or raw (raw body); default auto",
                            "default": "auto"
                        },
                        "timeout": {
                            "type": "integer",
                            "description": "Timeout in seconds",
                            "default": 30
                        }
                    },
                    "required": ["url"]
                }
            }
        },
        # ==================== Todo 管理 ====================
        {
            "type": "function",
            "function": {
                "name": "todo_write",
                "description": "Update the task checklist. Write operation; executes serially.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "todos": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "content": {"type": "string"},
                                    "status": {
                                        "type": "string",
                                        "enum": ["pending", "in_progress", "completed"]
                                    },
                                    "priority": {
                                        "type": "string",
                                        "enum": ["high", "medium", "low"]
                                    }
                                }
                            },
                            "description": "Task list items"
                        }
                    },
                    "required": ["todos"]
                }
            }
        },
        # ==================== 用户交互 ====================
        {
            "type": "function",
            "function": {
                "name": "clarify",
                "description": "Ask the user up to 5 clarification questions to confirm direction or choices before acting. Blocks for user input; executes serially.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "questions": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "title": {"type": "string", "description": "Short label (2-8 words)"},
                                    "prompt": {"type": "string", "description": "Question text"},
                                    "options": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "label": {"type": "string", "description": "Option label"},
                                                "detail": {"type": "string", "description": "Option description"}
                                            },
                                            "required": ["label"]
                                        }
                                    },
                                    "multiple": {"type": "boolean", "description": "Allow selecting multiple options", "default": False}
                                },
                                "required": ["prompt", "options"]
                            },
                            "description": "Question list (1-5 items)"
                        }
                    },
                    "required": ["questions"]
                }
            }
        },
        # ==================== PowerShell ====================
        {
            "type": "function",
            "function": {
                "name": "powershell",
                "description": "Run a PowerShell command on Windows. By default runs synchronously and waits up to `timeout` (<= 60000 ms). For long-running dev servers or watch jobs (npm run dev, uvicorn, etc.), set `run_in_background=True` to collect initial startup logs (~1.5s) and return a `task_id` without blocking; manage running tasks via `bg_process`. Avoid `more` and `findstr /C:`.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {
                            "type": "string",
                            "description": "PowerShell command to run"
                        },
                        "timeout": {
                            "type": "integer",
                            "description": "Timeout in milliseconds for synchronous commands (default 60000)",
                            "default": 60000
                        },
                        "run_in_background": {
                            "type": "boolean",
                            "description": "Start as a managed background process and return task_id after brief startup capture",
                            "default": False
                        }
                    },
                    "required": ["command"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "bg_process",
                "description": (
                    "Manage background processes started in the current session (via powershell run_in_background=True). Actions:\n"
                    "- list — list all session background tasks (task_id, status, PID, exit code, unread bytes)\n"
                    "- output {task_id, wait_ms?, max_chars?} — read incremental output since last check (optionally wait up to wait_ms)\n"
                    "- input {task_id, input, newline?} — send text to a running process's stdin\n"
                    "- kill {task_id} — terminate the process tree and collect final output"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["list", "output", "input", "kill"],
                            "description": "Management action"
                        },
                        "task_id": {
                            "type": "string",
                            "description": "Background task ID (required for output/input/kill)"
                        },
                        "input": {
                            "type": "string",
                            "description": "Text to write to stdin (required for action='input')"
                        },
                        "newline": {
                            "type": "boolean",
                            "description": "Append newline if missing when action='input'",
                            "default": True
                        },
                        "wait_ms": {
                            "type": "integer",
                            "description": "Max milliseconds to wait for new output or exit when action='output' (0-30000)",
                            "default": 0
                        },
                        "max_chars": {
                            "type": "integer",
                            "description": "Max incremental characters to return (keeps newest tail if exceeded)",
                            "default": 16000
                        }
                    },
                    "required": ["action"]
                }
            }
        },
        # ==================== 网络与内置浏览器 ====================
        {
            "type": "function",
            "function": {
                "name": "browser",
                "description": (
                    "Built-in desktop browser (WebView2; preserves login state/cookies, supports multi-tab and screenshots). Dispatch via action + params:\n"
                    "- search {query, engine?, tab_id?} — web search (Google default; stops on CAPTCHA for user handoff; falls back to Bing US on non-CAPTCHA load errors)\n"
                    "- navigate {url, wait_ms?, tab_id?} — open http/https URL and return [ref] elements + visible text\n"
                    "- snapshot {offset?, limit?, text_offset?, max_text?, tab_id?} — read/paginate [ref] elements, <select> options, and text (auto-attaches new console errors, uncaught exceptions, and 4xx/5xx network failures)\n"
                    "- screenshot {tab_id?} — capture PNG screenshot for vision inspection (with CSS viewport/DPR)\n"
                    "- logs {only_new?, include_warnings?, clear?, limit?, tab_id?} — read buffered console errors/warnings, uncaught JS exceptions, and 4xx/5xx failed network requests\n"
                    "- click {ref|selector|(x,y,coordinate_space?), button?, double_click?, tab_id?} — click element or viewport coordinates\n"
                    "- hover {ref|selector|(x,y,coordinate_space?), tab_id?} — hover over element or coordinates\n"
                    "- press_key {key, ref|selector?, tab_id?} — send real key or shortcut (Escape/Tab/Enter/ArrowDown/PageDown/Ctrl+A)\n"
                    "- select {ref|selector, value|label|index, tab_id?} — choose <select> option\n"
                    "- type {text, ref|selector, submit?, clear?, tab_id?} — fill input/textarea and optionally submit\n"
                    "- scroll {direction?, amount?, ref|selector?, tab_id?} — scroll page or inner container (up/down/top/bottom/left/right)\n"
                    "- wait {selector?, text?, gone?, timeout_ms?, tab_id?} — wait until selector/text appears or disappears\n"
                    "- back {tab_id?} | tabs {} | new_tab {url?, activate?} | switch_tab {tab_id} | close_tab {tab_id}\n"
                    "- help {topic?} — show full parameter docs and examples"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": [
                                "help",
                                "search",
                                "navigate",
                                "snapshot",
                                "screenshot",
                                "logs",
                                "click",
                                "hover",
                                "press_key",
                                "select",
                                "type",
                                "scroll",
                                "wait",
                                "back",
                                "tabs",
                                "new_tab",
                                "switch_tab",
                                "close_tab",
                            ],
                            "description": "Browser action to perform"
                        },
                        "params": {
                            "type": "object",
                            "description": "Action parameter object (e.g. {\"query\": \"...\"} or {\"ref\": 1})",
                            "additionalProperties": True
                        }
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "browser_download",
                "description": "Download a file directly into the active project workspace (documents, images, archives, etc.).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "Direct download URL"
                        },
                        "filename": {
                            "type": "string",
                            "description": "Output filename (optional, with extension)"
                        }
                    },
                    "required": ["url"]
                }
            }
        },
        # ==================== 技能管理 ====================
        {
            "type": "function",
            "function": {
                "name": "list_skills",
                "description": "List all available skills. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "load_skill",
                "description": "Load full instructions for a named skill. Read-only and concurrency-safe.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Skill name"
                        }
                    },
                    "required": ["name"]
                }
            }
        },
        # ==================== LSP 代码智能 ====================
        {
            "type": "function",
            "function": {
                "name": "lsp",
                "description": (
                    "Multi-language LSP code intelligence (Python, TypeScript/JS, Rust, Go, C/C++: "
                    "diagnostics, go-to-definition, find references, hover types, document/workspace symbols, "
                    "implementations, call hierarchy). Read-only and concurrency-safe."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "description": "LSP query action",
                            "enum": [
                                "diagnostics",
                                "go_to_definition",
                                "find_references",
                                "hover",
                                "document_symbol",
                                "workspace_symbol",
                                "go_to_implementation",
                                "prepare_call_hierarchy",
                                "incoming_calls",
                                "outgoing_calls"
                            ]
                        },
                        "file_path": {
                            "type": "string",
                            "description": "File path (recommended except for workspace_symbol; omit on diagnostics to read cached workspace diagnostics)"
                        },
                        "line": {
                            "type": "integer",
                            "description": "1-based line number (required for position-based queries)"
                        },
                        "character": {
                            "type": "integer",
                            "description": "1-based column/character offset (required for position-based queries)"
                        },
                        "query": {
                            "type": "string",
                            "description": "Workspace symbol query string (workspace_symbol only; empty returns all project symbols)",
                            "default": ""
                        },
                        "severity": {
                            "type": "string",
                            "description": "diagnostics only: 'all' returns errors and warnings (default), 'error' returns errors only",
                            "enum": ["all", "error"],
                            "default": "all"
                        }
                    },
                    "required": ["action"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "experience_write",
                "description": "Write one entry to the experience ledger. Entries persist across sessions and are retrieved by relevance in later turns. Use when the user explicitly asks you to remember a lesson, correction, constraint, or pitfall. One sentence per entry, at most 120 characters: the conclusion, not the process. No logs, step lists, file inventories, or dates.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "statement": {
                            "type": "string",
                            "description": "One-sentence conclusion, at most 120 characters"
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["correction", "constraint", "preference", "pitfall", "recipe", "reference"],
                            "description": "Entry kind; defaults to preference"
                        },
                        "rationale": {
                            "type": "string",
                            "description": "Optional reason, one sentence, at most 200 characters"
                        },
                        "scope": {
                            "type": "string",
                            "enum": ["project", "global"],
                            "description": "project (default) or global for rules that apply to every project"
                        },
                        "keywords": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional retrieval keywords"
                        }
                    },
                    "required": ["statement"]
                }
            }
        },
        # ==================== 子代理委派 ====================
        {
            "type": "function",
            "function": {
                "name": "subagent",
                "description": (
                    "Delegate an isolated read-only subagent for multi-file codebase exploration without polluting the main context. "
                    "Read-only; independent tasks may run in parallel. "
                    "Use read_file/grep directly when only 1-2 targeted reads are needed; delegate when surveying 3+ files."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "agent": {
                            "type": "string",
                            "description": "Subagent type: explore (cross-file code search and investigation)",
                            "enum": ["explore"],
                            "default": "explore"
                        },
                        "task": {
                            "type": "string",
                            "description": "Clear, self-contained task brief stating the goal and expected output (file paths, 1-based line numbers, symbol signatures)"
                        }
                    },
                    "required": ["agent", "task"]
                }
            }
        },
    ]
    return _drop_platform_only(tools)


def get_tools_definition_with_mcp(
    include_mcp: bool = True,
    mcp_manager=None,
    include_extensions: bool = True
) -> List[Dict[str, Any]]:
    """
    获取完整工具定义（包含 MCP 工具和扩展工具）
    
    Args:
        include_mcp: 是否包含 MCP 工具
        mcp_manager: MCP 管理器实例（可选，默认从全局获取）
        include_extensions: 是否包含扩展工具
    
    Returns:
        合并后的工具定义列表（顺序：base + MCP + extensions）
    """
    base_tools = get_tools_definition()
    
    # 合并 MCP 工具（优先）
    if include_mcp:
        try:
            from agent_core.mcp.mcp_integration import register_mcp_tools
            base_tools = register_mcp_tools(base_tools)
        except ImportError as e:
            logger.warning(f"[ToolDef] MCP integration not available: {e}")
        except Exception as e:
            logger.error(f"[ToolDef] Failed to merge MCP tools: {e}")
    
    # 合并扩展工具
    if include_extensions:
        try:
            from agent_core.extensions_loader import discover_extension_tools
            extension_tools = discover_extension_tools()
            if extension_tools:
                base_tools = base_tools + extension_tools
                logger.info(f"[ToolDef] Loaded {len(extension_tools)} extension tools")
        except ImportError as e:
            logger.warning(f"[ToolDef] Extension loader not available: {e}")
        except Exception as e:
            logger.error(f"[ToolDef] Failed to merge extension tools: {e}")
    
    return base_tools
