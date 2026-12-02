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
                "description": "读取文件内容。支持文本文件、代码文件、配置文件等。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "文件路径（绝对路径或相对路径）"
                        },
                        "start_line": {
                            "type": "integer",
                            "description": "起始行号（可选）"
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "结束行号（可选）"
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
                "description": "写入文件内容。如果文件不存在则创建。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "文件路径"
                        },
                        "content": {
                            "type": "string",
                            "description": "要写入的内容"
                        },
                        "mode": {
                            "type": "string",
                            "description": "写入模式",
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
                "description": "编辑文件。支持三种模式（优先级从高到低）：\n1.【最推荐】搜索-替换块：提供 search_block 和 replace_block。search_block 包含要替换的代码片段及其上下文（前后各 1-3 行），引擎使用模糊匹配自动定位唯一位置。容忍缩进/空白差异，自动处理多候选歧义。类似主流 AI 编程工具的编辑方式，最健壮。\n2.【推荐】字符串匹配替换：提供 old_string 和 new_string，精确查找并替换文件中的文本片段。old_string 必须在文件中唯一出现（除非指定 replace_all=true）。\n3. 行号编辑：提供 operation 和 line_number，按行号进行插入/删除/替换。\n\n使用前必须先用 read_file 读取目标文件。search_block/old_string 必须从 read_file 返回的行号前缀后的实际文件内容中复制（保留精确的缩进和空格），不能包含行号前缀。\n\n优先创建新文件使用 write_file，本工具仅用于编辑已存在的文件。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "文件路径（绝对路径或相对于项目目录的路径）"
                        },
                        "search_block": {
                            "type": "string",
                            "description": "【搜索-替换块模式 — 最推荐】要替换的代码片段及其上下文（建议包含前后各 1-3 行）。引擎使用模糊匹配自动定位，容忍缩进/空白差异。必须提供足够上下文以确保唯一匹配。"
                        },
                        "replace_block": {
                            "type": "string",
                            "description": "【搜索-替换块模式 — 最推荐】替换后的新代码片段。保持与 search_block 相同的缩进结构。删除内容时传空字符串或仅保留上下文行。"
                        },
                        "old_string": {
                            "type": "string",
                            "description": "【字符串匹配模式 — 推荐】要替换的旧文本片段。必须从文件中精确复制（含缩进、空格、换行）。必须在文件中唯一出现，否则编辑会失败。如果多处出现，请提供更多上下文行使其唯一，或使用 replace_all=true。"
                        },
                        "new_string": {
                            "type": "string",
                            "description": "【字符串匹配模式 — 推荐】替换后的新文本片段。删除内容时传空字符串。"
                        },
                        "replace_all": {
                            "type": "boolean",
                            "description": "是否替换文件中所有匹配 old_string 的位置。默认 false（要求唯一匹配）。设为 true 可用于重命名变量等批量替换。",
                            "default": False
                        },
                        "operation": {
                            "type": "string",
                            "description": "【行号模式 — 备用】操作类型。字符串匹配模式下不需要此参数。",
                            "enum": ["insert", "delete", "replace"]
                        },
                        "line_number": {
                            "type": "integer",
                            "description": "【行号模式 — 备用】行号（从1开始）。字符串匹配模式下不需要此参数。"
                        },
                        "content": {
                            "type": "string",
                            "description": "【行号模式 — 备用】插入/替换的内容。字符串匹配模式下使用 new_string。"
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "【行号模式 — 备用】结束行号（用于范围删除/替换）。"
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
                "description": "删除文件或目录。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "要删除的文件或目录路径"
                        },
                        "recursive": {
                            "type": "boolean",
                            "description": "是否递归删除目录",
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
                "description": "移动/重命名文件或目录。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "源路径"
                        },
                        "destination": {
                            "type": "string",
                            "description": "目标路径"
                        }
                    },
                    "required": ["source", "destination"]
                }
            }
        },
        # ==================== 目录操作 ====================
        {
            "type": "function",
            "function": {
                "name": "get_file_info",
                "description": "获取文件或目录的详细信息。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "文件或目录路径"
                        }
                    },
                    "required": ["path"]
                }
            }
        },
        # ==================== 搜索 ====================
        {
            "type": "function",
            "function": {
                "name": "grep",
                "description": (
                    "搜索文件内容（基于 ripgrep，不可用时自动回退到 Python 搜索）。只读操作，可并发执行。\n"
                    "关键行为：\n"
                    "- 默认启用 smart-case（全小写模式自动忽略大小写，含大写字母则区分大小写）；传 -i=true 可强制忽略大小写。\n"
                    "- 搜索包含 () [] . $ \\ 等字符的代码片段时传 fixed_strings=true（等价 rg -F），避免被解析为正则。\n"
                    "- 默认遵循 .gitignore 并跳过隐藏目录；需搜索 .github/.pebble 等隐藏文件或被忽略目录时传 include_hidden=true / no_ignore=true（显式指向具体文件或隐藏目录时也会自动包含）。\n"
                    "- glob 支持 *.py、*.{ts,vue} 及逗号分隔 *.ts,*.vue。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {
                            "type": "string",
                            "description": "搜索模式（默认正则表达式；按字面字符串搜索代码片段时请设 fixed_strings=true）"
                        },
                        "path": {
                            "type": "string",
                            "description": "搜索文件或目录路径（省略则搜索当前项目根目录）"
                        },
                        "glob": {
                            "type": "string",
                            "description": "文件过滤模式（如 *.py、src/**/*.ts、*.{ts,vue} 或逗号分隔 *.ts,*.vue）"
                        },
                        "output_mode": {
                            "type": "string",
                            "description": "输出模式",
                            "enum": ["files_with_matches", "content", "count"],
                            "default": "files_with_matches"
                        },
                        "fixed_strings": {
                            "type": "boolean",
                            "description": "按字面字符串精确匹配而非正则表达式（包含 () [] . $ \\ 等符号时建议 true）",
                            "default": False
                        },
                        "-i": {
                            "type": "boolean",
                            "description": "强制忽略大小写（默认 false 时仍启用 smart-case：全小写搜索自动忽略大小写）",
                            "default": False
                        },
                        "-n": {
                            "type": "boolean",
                            "description": "显示行号",
                            "default": True
                        },
                        "-A": {
                            "type": "integer",
                            "description": "显示匹配后的行数"
                        },
                        "-B": {
                            "type": "integer",
                            "description": "显示匹配前的行数"
                        },
                        "-C": {
                            "type": "integer",
                            "description": "显示匹配前后的行数"
                        },
                        "type": {
                            "type": "string",
                            "description": "文件类型（如 py、ts、js、vue、rust、md 等）"
                        },
                        "include_hidden": {
                            "type": "boolean",
                            "description": "是否搜索隐藏文件与目录（如 .github、.env）",
                            "default": False
                        },
                        "no_ignore": {
                            "type": "boolean",
                            "description": "是否忽略 .gitignore/.ignore 规则",
                            "default": False
                        },
                        "multiline": {
                            "type": "boolean",
                            "description": "启用跨行正则匹配",
                            "default": False
                        },
                        "head_limit": {
                            "type": "integer",
                            "description": "结果数量限制（0 表示不限制）",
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
                "description": "使用 glob 模式匹配查找文件。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {
                            "type": "string",
                            "description": "glob 模式（如 **/*.py）"
                        },
                        "path": {
                            "type": "string",
                            "description": "搜索路径"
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
                "description": "列出目录内容。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "目录路径"
                        },
                        "ignore": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "忽略的模式列表"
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
                "description": "获取Git状态。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "repo_path": {
                            "type": "string",
                            "description": "仓库路径",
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
                "description": "获取Git日志。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "repo_path": {
                            "type": "string",
                            "description": "仓库路径",
                            "default": "."
                        },
                        "count": {
                            "type": "integer",
                            "description": "提交数量",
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
                "description": "获取Git差异。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "repo_path": {
                            "type": "string",
                            "description": "仓库路径",
                            "default": "."
                        },
                        "target": {
                            "type": "string",
                            "description": "比较目标"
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
                "description": "抓取网页内容。纯 HTTP 请求，不执行 JS；需要 JS 渲染或页面交互时改用 chrome_devtools MCP 的 navigate_page。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "URL地址，必须以 http:// 或 https:// 开头"
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["auto", "text", "raw"],
                            "description": "auto：按 Content-Type 决定（HTML 剥标签，其余原样）；text：强制剥标签返回正文；raw：返回原始响应体。默认 auto",
                            "default": "auto"
                        },
                        "timeout": {
                            "type": "integer",
                            "description": "超时时间（秒）",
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
                "description": "更新任务列表。写操作，需要串行执行。",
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
                            "description": "任务列表"
                        }
                    },
                    "required": ["todos"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "todo_read",
                "description": "读取当前任务列表。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            }
        },
        # ==================== 用户交互 ====================
        {
            "type": "function",
            "function": {
                "name": "clarify",
                "description": "向用户提出澄清问题（最多 5 个），用于在动手前确认方向或选择。需要等待用户响应，必须串行执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "questions": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "title": {"type": "string", "description": "短标题，2-8 字"},
                                    "prompt": {"type": "string", "description": "问题正文"},
                                    "options": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "label": {"type": "string", "description": "选项文字"},
                                                "detail": {"type": "string", "description": "选项说明"}
                                            },
                                            "required": ["label"]
                                        }
                                    },
                                    "multiple": {"type": "boolean", "description": "是否允许多选", "default": False}
                                },
                                "required": ["prompt", "options"]
                            },
                            "description": "问题列表（1-5 个）"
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
                "description": "Run a PowerShell command and return its output; use it for Windows-native work and for officecli (add $env:LOCALAPPDATA\\OfficeCLI to PATH first). The whole output is read back into the context, so redirect anything over a few KB to a file and read it back with read_file or grep (command > log 2>&1). Avoid the more pager and findstr /C:. Keep timeout at 60000 ms (60 s) or less; for long jobs write a log file and poll it.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {
                            "type": "string",
                            "description": "PowerShell command to run"
                        },
                        "timeout": {
                            "type": "integer",
                            "description": "Timeout in milliseconds",
                            "default": 60000
                        },
                        "run_in_background": {
                            "type": "boolean",
                            "description": "Run the command in the background",
                            "default": False
                        }
                    },
                    "required": ["command"]
                }
            }
        },
        # ==================== 网络与内置浏览器 ====================
        {
            "type": "function",
            "function": {
                "name": "browser",
                "description": (
                    "内置桌面真实浏览器（WebView2，保留登录态与 Cookie，支持多标签页与视觉截图）。通过 action + params 调度子功能：\n"
                    "- search {query, engine?, tab_id?} — 联网搜索（默认 Google；遇人机验证立即停止并提示用户手动完成；仅非验证加载失败时降级 Bing 国际版）\n"
                    "- navigate {url, wait_ms?, tab_id?} — 打开 http/https 页面并返回 [ref] 与可见文本\n"
                    "- snapshot {offset?, limit?, text_offset?, max_text?, tab_id?} — 读取/分页获取当前页 [ref]、<select> 选项及正文\n"
                    "- screenshot {tab_id?} — 截取 PNG 视觉截图附入对话供看图（返回图像尺寸与 CSS 视口/DPR）\n"
                    "- click {ref|selector|(x,y,coordinate_space?), button?, double_click?, tab_id?} — 点击元素或视口坐标\n"
                    "- hover {ref|selector|(x,y,coordinate_space?), tab_id?} — 鼠标悬停触发菜单/Tooltip\n"
                    "- press_key {key, ref|selector?, tab_id?} — 发送真实按键或组合键（Escape/Tab/Enter/ArrowDown/PageDown/Ctrl+A 等）\n"
                    "- select {ref|selector, value|label|index, tab_id?} — 选择 <select> 下拉框选项\n"
                    "- type {text, ref|selector, submit?, clear?, tab_id?} — 在输入框填表并可选回车提交\n"
                    "- scroll {direction?, amount?, ref|selector?, tab_id?} — 滚动页面或指定内部容器（up/down/top/bottom/left/right）\n"
                    "- wait {selector?, text?, gone?, timeout_ms?, tab_id?} — 条件等待元素/文本出现或消失\n"
                    "- back {tab_id?} | tabs {} | new_tab {url?, activate?} | switch_tab {tab_id} | close_tab {tab_id}\n"
                    "- help {topic?} — 查看指定 action 或全部动作的完整参数说明与示例"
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
                            "description": "要执行的浏览器子操作"
                        },
                        "params": {
                            "type": "object",
                            "description": "该 action 对应的参数对象（如 {\"query\": \"...\"} 或 {\"ref\": 1}）",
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
                "description": "下载文件并保存到当前项目工作区目录。支持文档(pdf/doc/xlsx)、图片(png/jpg)、压缩包(zip/rar)等常见文件。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "文件的直接下载URL"
                        },
                        "filename": {
                            "type": "string",
                            "description": "保存的文件名（可选，包含扩展名）"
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
                "description": "列出所有可用的技能。只读操作，可以并发执行。",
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
                "description": "加载指定技能的完整内容。只读操作，可以并发执行。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "技能名称"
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
                    "LSP 代码智能查询（支持定义跳转、引用查找、悬停类型、文档/工作区符号、接口实现、调用层次）。"
                    "只读操作，可以并发执行。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "description": "LSP 操作类型",
                            "enum": [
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
                            "description": "文件路径（除 workspace_symbol 外均必需）"
                        },
                        "line": {
                            "type": "integer",
                            "description": "行号（从1开始；位置类操作必需）"
                        },
                        "character": {
                            "type": "integer",
                            "description": "列号/字符位置（从1开始；位置类操作必需）"
                        },
                        "query": {
                            "type": "string",
                            "description": "工作区符号搜索关键词（仅 workspace_symbol 使用，留空返回所有项目符号）",
                            "default": ""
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
        {
            "type": "function",
            "function": {
                "name": "experience_update",
                "description": "Update an existing experience ledger entry and return a before/after comparison. Scope and project_id are fixed and cannot be changed. Deletion is not available through tools.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": "Experience entry id"
                        },
                        "statement": {
                            "type": "string",
                            "description": "New one-sentence conclusion, at most 120 characters"
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["correction", "constraint", "preference", "pitfall", "recipe", "reference"],
                            "description": "New entry kind"
                        },
                        "rationale": {
                            "type": "string",
                            "description": "New reason, one sentence, at most 200 characters"
                        },
                        "confidence": {
                            "type": "number",
                            "description": "New confidence between 0 and 1"
                        }
                    },
                    "required": ["id"]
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
