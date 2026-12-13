"""Language-server code intelligence tools."""

import asyncio
import logging
import os
from typing import Any, Dict, List, Optional



logger = logging.getLogger(__name__)


class LspToolsMixin:

    async def _lsp_diagnostics_after_write(self, file_path: str) -> str:
        """
        写入文件后自动获取 LSP 诊断，拼接到工具返回值中。

        完全静默——LSP 不可用或不支持该语言时返回空字符串，不抛出异常。
        """
        try:
            from ..lsp_client import get_language_group_for_file, get_lsp_manager
            if not get_language_group_for_file(file_path):
                return ""

            client = await get_lsp_manager().get_client_for_file(
                self._current_project_path, file_path
            )
            if client is None:
                return ""

            await client.touch_file(file_path)
            diagnostics = await client.wait_for_diagnostics(file_path, timeout=3.0)
            report = client.report_diagnostics(
                file_path, diagnostics, include_warnings=False
            )

            if report:
                return f"\n\nLSP 检测到以下错误，请修复：\n{report}"
            return ""
        except Exception:
            return ""

    async def _ensure_lsp_initialized(self, file_path: Optional[str] = None) -> Optional[Any]:
        """按当前项目（及可选文件路径对应的语言）获取或初始化 LspClient。"""
        try:
            from ..lsp_client import get_lsp_manager
            project_path = self._current_project_path
            if not os.path.isabs(project_path):
                project_path = os.path.abspath(project_path)
            manager = get_lsp_manager()
            if file_path:
                return await manager.get_client_for_file(project_path, file_path)
            clients = await manager.ensure_project_clients(project_path)
            return clients[0] if clients else None
        except Exception as e:
            logger.error(f"[ToolExecutor] Failed to initialize LSP client: {e}")
            return None

    async def _resolve_file_and_client(
        self, file_path: str
    ) -> tuple[Optional[str], Optional[Any], Optional[str]]:
        """解析文件路径并获取对应语言的 LspClient，失败时返回可读错误。"""
        resolved = self._resolve_lsp_file_path(file_path)
        if not resolved:
            return None, None, f"Error: 文件不存在或不是有效文件: {file_path}"

        from ..lsp_client import get_language_group_for_file
        lang = get_language_group_for_file(resolved)
        if not lang:
            ext = os.path.splitext(resolved)[1] or os.path.basename(resolved)
            return resolved, None, f"Error: 暂不支持该文件类型的 LSP 分析: {ext}"

        client = await self._ensure_lsp_initialized(resolved)
        if not client:
            return resolved, None, self._lsp_not_available_message(language_group=lang)
        return resolved, client, None


    def _resolve_lsp_file_path(self, file_path: str) -> Optional[str]:
        """
        解析 LSP 文件路径
        
        支持相对路径（相对于项目目录）和绝对路径。
        检查文件是否存在且是普通文件。
        
        Args:
            file_path: 用户提供的文件路径
        
        Returns:
            解析后的绝对路径，或 None（无效路径）
        """
        if not file_path:
            return None
        
        resolved = self._resolve_path(file_path)
        
        if not os.path.exists(resolved):
            return None
        
        if not os.path.isfile(resolved):
            return None
        
        return os.path.abspath(resolved)


    async def _tool_lsp(
        self,
        action: str,
        file_path: str = "",
        line: int = 0,
        character: int = 0,
        query: str = "",
        severity: str = "all",
    ) -> str:
        """Unified LSP code intelligence dispatcher."""
        act = (action or "").strip()
        if not act:
            return "Error: action is required"

        dispatch = {
            "diagnostics": lambda: self._tool_lsp_diagnostics(file_path, severity),
            "go_to_definition": lambda: self._tool_lsp_go_to_definition(file_path, line, character),
            "find_references": lambda: self._tool_lsp_find_references(file_path, line, character),
            "hover": lambda: self._tool_lsp_hover(file_path, line, character),
            "document_symbol": lambda: self._tool_lsp_document_symbol(file_path),
            "workspace_symbol": lambda: self._tool_lsp_workspace_symbol(query),
            "go_to_implementation": lambda: self._tool_lsp_go_to_implementation(file_path, line, character),
            "prepare_call_hierarchy": lambda: self._tool_lsp_prepare_call_hierarchy(file_path, line, character),
            "incoming_calls": lambda: self._tool_lsp_incoming_calls(file_path, line, character),
            "outgoing_calls": lambda: self._tool_lsp_outgoing_calls(file_path, line, character),
        }
        fn = dispatch.get(act)
        if fn is None:
            valid = ", ".join(sorted(dispatch))
            return f"Error: unknown lsp action '{act}'. Valid actions: {valid}"
        return await fn()

    async def _tool_lsp_diagnostics(
        self, file_path: str = "", severity: str = "all"
    ) -> str:
        """LSP: 主动查询单文件或已激活工作区缓存的诊断报错。"""
        sev_norm = (severity or "all").strip().lower()
        if sev_norm not in ("all", "error"):
            return f"Error: invalid severity '{severity}'. Expected 'all' or 'error'."
        include_warnings = sev_norm != "error"

        if file_path:
            resolved, client, err = await self._resolve_file_and_client(file_path)
            if err:
                return err
            try:
                await client.touch_file(resolved)
                diagnostics = await client.wait_for_diagnostics(resolved, timeout=3.0)
                from ..lsp_client import uri_to_relative_path, path_to_uri
                rel_path = uri_to_relative_path(path_to_uri(resolved), self._current_project_path)
                report = client.report_diagnostics(
                    rel_path, diagnostics, include_warnings=include_warnings
                )
                server_name = client.get_state().server_display_name or client.language_group
                if not report:
                    return f"未发现诊断问题（{rel_path}，{server_name}）。"
                return f"诊断结果 ({server_name}):\n{report}"
            except ConnectionError as e:
                return f"Error: LSP 服务器未连接: {e}"
            except asyncio.TimeoutError:
                return "Error: LSP 请求超时"
            except Exception as e:
                return f"Error: LSP diagnostics 失败: {e}"

        from ..lsp_client import get_lsp_manager, uri_to_relative_path, path_to_uri
        clients = await get_lsp_manager().ensure_project_clients(self._current_project_path)
        if not clients:
            return self._lsp_not_available_message()

        reports: List[str] = []
        for client in clients:
            all_diags = client.get_all_diagnostics()
            for diag_path, diags in sorted(all_diags.items()):
                rel_path = uri_to_relative_path(path_to_uri(diag_path), self._current_project_path)
                report = client.report_diagnostics(
                    rel_path, diags, include_warnings=include_warnings
                )
                if report:
                    reports.append(report)

        if not reports:
            servers = ", ".join(
                c.get_state().server_display_name or c.language_group for c in clients
            )
            return (
                f"当前工作区缓存中未发现诊断问题（已加载: {servers}）。\n"
                f"注：未传 file_path 时仅汇总语言服务器已打开/分析过的文件；如需强制检查指定文件，请传入 file_path。"
            )
        return (
            "\n\n".join(reports)
            + "\n\n（注：工作区汇总来自当前已加载语言服务器分析过的文件；如需刷新单文件请传入 file_path。）"
        )

    async def _tool_lsp_go_to_definition(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 跳转到定义"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            locations = await client.go_to_definition(resolved, line, character)
            return self._format_lsp_locations("定义", locations, self._current_project_path)
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP go_to_definition 失败: {e}"

    async def _tool_lsp_find_references(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 查找引用"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            locations = await client.find_references(resolved, line, character)
            return self._format_lsp_locations("引用", locations, self._current_project_path)
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP find_references 失败: {e}"

    async def _tool_lsp_hover(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 悬停信息"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            text = await client.hover(resolved, line, character)
            if text:
                return f"Hover 信息 ({os.path.basename(resolved)}:{line}:{character}):\n\n{text}"
            return f"该位置 ({os.path.basename(resolved)}:{line}:{character}) 没有可用的悬停信息。可能光标不处于任何符号上，或 LSP 服务器尚未完成索引。"
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP hover 失败: {e}"

    async def _tool_lsp_document_symbol(
        self, file_path: str
    ) -> str:
        """LSP: 文档符号"""
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            symbols = await client.document_symbol(resolved)
            if not symbols:
                return f"文件 {os.path.basename(resolved)} 中没有找到符号。可能文件为空或 LSP 服务器尚未完成索引。"

            return self._format_lsp_symbols("文档符号", symbols, self._current_project_path)
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP document_symbol 失败: {e}"

    async def _tool_lsp_workspace_symbol(
        self, query: str
    ) -> str:
        """LSP: 工作区符号搜索（聚合当前项目所有已激活语言服务器）。"""
        from ..lsp_client import get_lsp_manager
        clients = await get_lsp_manager().ensure_project_clients(self._current_project_path)
        if not clients:
            return self._lsp_not_available_message()

        all_symbols: List[Any] = []
        last_error: Optional[str] = None
        for client in clients:
            try:
                syms = await client.workspace_symbol(query)
                if syms:
                    all_symbols.extend(syms)
            except ConnectionError as e:
                last_error = f"Error: LSP 服务器未连接: {e}"
            except asyncio.TimeoutError:
                last_error = "Error: LSP 请求超时"
            except Exception as e:
                last_error = f"Error: LSP workspace_symbol 失败: {e}"

        if not all_symbols:
            if last_error:
                return last_error
            if query:
                return f"在项目中未找到匹配 '{query}' 的符号。"
            return "项目中未找到任何符号。可能 LSP 服务器尚未完成项目索引。"

        return self._format_lsp_symbols(
            "工作区符号搜索" + (f" (查询: '{query}')" if query else ""),
            all_symbols,
            self._current_project_path,
        )

    async def _tool_lsp_go_to_implementation(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 跳转到实现"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            locations = await client.go_to_implementation(resolved, line, character)
            return self._format_lsp_locations("实现", locations, self._current_project_path)
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP go_to_implementation 失败: {e}"

    async def _tool_lsp_prepare_call_hierarchy(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 准备调用层次"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            items = await client.prepare_call_hierarchy(resolved, line, character)
            if not items:
                return f"该位置 ({os.path.basename(resolved)}:{line}:{character}) 没有可用的调用层次。可能光标不处于函数/方法上。"

            return self._format_lsp_call_hierarchy_items("调用层次入口", items, self._current_project_path)
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP prepare_call_hierarchy 失败: {e}"

    async def _tool_lsp_incoming_calls(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 传入调用"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            calls = await client.incoming_calls(resolved, line, character)
            if not calls:
                return "未找到传入调用（没有其他函数调用此函数）。"

            return self._format_lsp_call_hierarchy_calls("传入调用", calls, self._current_project_path, direction="incoming")
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP incoming_calls 失败: {e}"

    async def _tool_lsp_outgoing_calls(
        self, file_path: str, line: int, character: int
    ) -> str:
        """LSP: 传出调用"""
        if line <= 0 or character <= 0:
            return "Error: line 和 character 必须大于 0"
        resolved, client, err = await self._resolve_file_and_client(file_path)
        if err:
            return err

        try:
            calls = await client.outgoing_calls(resolved, line, character)
            if not calls:
                return "未找到传出调用（此函数不调用任何其他函数）。"

            return self._format_lsp_call_hierarchy_calls("传出调用", calls, self._current_project_path, direction="outgoing")
        except ConnectionError as e:
            return f"Error: LSP 服务器未连接: {e}"
        except asyncio.TimeoutError:
            return "Error: LSP 请求超时"
        except Exception as e:
            return f"Error: LSP outgoing_calls 失败: {e}"

    def _lsp_not_available_message(self, language_group: Optional[str] = None) -> str:
        """LSP 不可用时的提示消息"""
        hints = {
            "python": "Python: npm install -g pyright 或 pip install jedi-language-server",
            "typescript": "TypeScript/JS: npm install -g @vtsls/language-server 或 typescript-language-server",
            "rust": "Rust: rustup component add rust-analyzer",
            "go": "Go: go install golang.org/x/tools/gopls@latest",
            "cpp": "C/C++: 安装 LLVM/clangd 并确保 clangd 在 PATH 中",
        }
        if language_group and language_group in hints:
            return f"{language_group} 的 LSP 服务器不可用。\n\n请安装对应语言服务器:\n  {hints[language_group]}"
        all_hints = "\n".join(f"- {v}" for v in hints.values())
        return f"LSP 服务器不可用。\n\n请安装对应语言的 LSP 服务器：\n{all_hints}"


    def _format_lsp_locations(
        self, label: str, locations: List[Any], project_path: str
    ) -> str:
        """格式化 LSP 位置列表"""
        from ..lsp_client import uri_to_relative_path
        
        if not locations:
            return f"未找到{label}。可能光标不处于符号上，或 LSP 服务器尚未完成索引。"
        
        if len(locations) == 1:
            loc = locations[0]
            rel_path = uri_to_relative_path(loc.uri, project_path)
            return f"{label}位于: {rel_path}:{loc.line}:{loc.character}"
        
        # 按文件分组
        by_file: Dict[str, List[Any]] = {}
        for loc in locations:
            rel_path = uri_to_relative_path(loc.uri, project_path)
            if rel_path not in by_file:
                by_file[rel_path] = []
            by_file[rel_path].append(loc)
        
        lines = [f"找到 {len(locations)} 个{label}，分布在 {len(by_file)} 个文件中:"]
        
        for file_path, locs in by_file.items():
            lines.append(f"\n{file_path}:")
            for loc in locs:
                lines.append(f"  行 {loc.line}:{loc.character}")
        
        return "\n".join(lines)


    def _format_lsp_symbols(
        self, label: str, symbols: List[Any], project_path: str
    ) -> str:
        """格式化 LSP 符号列表"""
        from ..lsp_client import uri_to_relative_path
        
        if not symbols:
            return "未找到符号。"
        
        # 按文件分组
        by_file: Dict[str, List[Any]] = {}
        for sym in symbols:
            uri = getattr(sym, 'uri', '')
            rel_path = uri_to_relative_path(uri, project_path) if uri else project_path
            if rel_path not in by_file:
                by_file[rel_path] = []
            by_file[rel_path].append(sym)
        
        lines = [f"{label}: 共 {len(symbols)} 个符号"]
        
        for file_path, syms in by_file.items():
            lines.append(f"\n{file_path}:")
            for sym in syms:
                name = getattr(sym, 'name', '???')
                kind_name = getattr(sym, 'kind_name', '')
                line = getattr(sym, 'line', 0)
                container = getattr(sym, 'container_name', None)
                detail = getattr(sym, 'detail', None)
                
                symbol_line = f"  {name} ({kind_name}) - 行 {line}"
                if container:
                    symbol_line += f" in {container}"
                if detail:
                    symbol_line += f" [{detail}]"
                
                lines.append(symbol_line)
        
        return "\n".join(lines)


    def _format_lsp_call_hierarchy_items(
        self, label: str, items: List[Any], project_path: str
    ) -> str:
        """格式化调用层次入口项"""
        from ..lsp_client import uri_to_relative_path
        
        if not items:
            return "未找到调用层次项。"
        
        if len(items) == 1:
            item = items[0]
            name = getattr(item, 'name', '???')
            kind_name = getattr(item, 'kind_name', '')
            rel_path = uri_to_relative_path(item.uri, project_path)
            line = getattr(item, 'line', 0)
            detail = getattr(item, 'detail', None)
            
            result = f"{label}: {name} ({kind_name}) - {rel_path}:{line}"
            if detail:
                result += f" [{detail}]"
            return result
        
        lines = [f"找到 {len(items)} 个{label}:"]
        for item in items:
            name = getattr(item, 'name', '???')
            kind_name = getattr(item, 'kind_name', '')
            rel_path = uri_to_relative_path(item.uri, project_path)
            line = getattr(item, 'line', 0)
            lines.append(f"  {name} ({kind_name}) - {rel_path}:{line}")
        
        return "\n".join(lines)


    def _format_lsp_call_hierarchy_calls(
        self, label: str, calls: List[Any], project_path: str, direction: str
    ) -> str:
        """格式化调用层次调用关系"""
        from ..lsp_client import uri_to_relative_path
        
        if not calls:
            return f"未找到{label}。"
        
        # 按文件分组
        by_file: Dict[str, List[Any]] = {}
        for call in calls:
            item = call.from_item if direction == "incoming" else call.to_item
            if not item:
                continue
            rel_path = uri_to_relative_path(item.uri, project_path)
            if rel_path not in by_file:
                by_file[rel_path] = []
            by_file[rel_path].append(call)
        
        lines = [f"找到 {len(calls)} 个{label}:"]
        
        for file_path, file_calls in by_file.items():
            lines.append(f"\n{file_path}:")
            for call in file_calls:
                item = call.from_item if direction == "incoming" else call.to_item
                if not item:
                    continue
                
                name = getattr(item, 'name', '???')
                kind_name = getattr(item, 'kind_name', '')
                line = getattr(item, 'line', 0)
                
                call_line = f"  {name} ({kind_name}) - 行 {line}"
                
                # 显示调用点
                from_ranges = getattr(call, 'from_ranges', [])
                if from_ranges:
                    call_sites = []
                    for r in from_ranges:
                        if isinstance(r, dict):
                            start = r.get("start", {})
                            call_sites.append(f"{start.get('line', 0) + 1}:{start.get('character', 0) + 1}")
                    if call_sites:
                        if direction == "incoming":
                            call_line += f" [调用位置: {', '.join(call_sites)}]"
                        else:
                            call_line += f" [从此处调用: {', '.join(call_sites)}]"
                
                lines.append(call_line)
        
        return "\n".join(lines)
