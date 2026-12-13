"""Filesystem, search and repository tools."""

import asyncio
import base64
import difflib
import fnmatch
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


from ..truncation_manager import truncate_output

logger = logging.getLogger(__name__)


def _resolve_rg():
    """Locate the ripgrep binary used by the grep tool.

    Order: the copy bundled into the packaged app, the copy in the repository's
    vendor directory, then whatever `rg` resolves to on PATH. The bundled copy
    is what makes grep work in the shipped build, where PATH usually has no
    ripgrep; the vendor copy keeps dev runs on a known version instead of
    whatever the machine happens to have installed.
    """
    exe = "rg.exe" if os.name == "nt" else "rg"
    roots = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        roots.append(bundle)
    # agent_core/tool_impl/filesystem.py -> project root
    roots.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    for root in roots:
        candidate = os.path.join(root, "vendor", "ripgrep", exe)
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("rg")


def _glob_match(rel_path: str, pattern: str) -> bool:
    """Match a relative path against a glob pattern, globstar included.

    Matching is segment by segment, so `*` never crosses a separator and `**`
    stands for zero or more segments: `**/*.py` matches `b.py` and `a/b.py`,
    while `src/*.ts` matches `src/a.ts` but not `src/a/b.ts`. The earlier code
    compared the pattern against the bare file name, so any pattern carrying a
    directory prefix (`knowledgesource/content.md`) matched nothing at all.
    """
    rel_parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    pat_parts = [p for p in pattern.replace("\\", "/").split("/") if p]

    def walk(rel, pat):
        if not pat:
            return not rel
        head = pat[0]
        if head == "**":
            return any(walk(rel[i:], pat[1:]) for i in range(len(rel) + 1))
        if not rel:
            return False
        if not fnmatch.fnmatchcase(rel[0], head):
            return False
        return walk(rel[1:], pat[1:])

    return walk(rel_parts, pat_parts)



_SEARCH_SKIP_DIRS = {
    ".git", ".svn", ".hg",
    "node_modules", "__pycache__", "venv", ".venv",
    "dist", "build", "target", ".next", ".nuxt", ".output", ".cache",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "coverage", "htmlcov",
}


_SEARCH_SKIP_EXTS = {
    # 可执行 / 库 / 编译产物
    ".exe", ".dll", ".so", ".dylib", ".bin", ".pkg", ".pyz", ".pyc", ".pyo",
    ".rlib", ".rmeta", ".lib", ".obj", ".o", ".a", ".class", ".jar",
    # 归档 / 打包 / 安装介质
    ".zip", ".7z", ".rar", ".gz", ".bz2", ".xz", ".tar", ".whl", ".msi", ".iso", ".nupkg",
    # 数据库 / 二进制数据
    ".db", ".sqlite", ".sqlite3", ".mdb", ".pdb", ".dmp",
    # 媒体
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svgz",
    ".mp3", ".mp4", ".wav", ".flac", ".avi", ".mkv", ".mov", ".webm",
    # 字体
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    # 文档（压缩容器格式，文本搜索无意义）
    ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp",
}


_GREP_TYPE_EXTS = {
    "py": (".py", ".pyi"),
    "python": (".py", ".pyi"),
    "ts": (".cts", ".mts", ".ts", ".tsx"),
    "typescript": (".cts", ".mts", ".ts", ".tsx"),
    "js": (".cjs", ".js", ".jsx", ".mjs", ".vue"),
    "javascript": (".cjs", ".js", ".jsx", ".mjs", ".vue"),
    "vue": (".vue",),
    "md": (".markdown", ".md", ".mdown", ".mdwn", ".mdx", ".mkd", ".mkdn"),
    "markdown": (".markdown", ".md", ".mdown", ".mdwn", ".mdx", ".mkd", ".mkdn"),
    "json": (".json",),
    "yaml": (".yaml", ".yml"),
    "yml": (".yaml", ".yml"),
    "css": (".css",),
    "html": (".html", ".htm"),
    "rust": (".rs",),
    "rs": (".rs",),
    "go": (".go",),
}


_REGEX_META_RE = re.compile(r"[()\[\]{}+?$^.*\\|]")


_SEARCH_TIME_BUDGET = 30.0           # 内部时间预算（秒）


_SEARCH_OUTER_TIMEOUT = 35.0         # 外部兜底超时（秒，防单次 IO 卡死）


def _split_glob_patterns(glob_pattern: str) -> List[str]:
    """Normalize Windows slashes and split comma-separated globs outside braces."""
    if not glob_pattern:
        return []
    norm = glob_pattern.replace("\\", "/").strip()
    if not norm:
        return []
    if "," in norm and "{" not in norm and "}" not in norm:
        return [part.strip() for part in norm.split(",") if part.strip()]
    return [norm]


def _has_dot_segment(raw_path: str, resolved_path: str, project_path: str) -> bool:
    """True when an explicit search path points inside a dot-prefixed file/dir."""
    parts = [p for p in raw_path.replace("\\", "/").split("/") if p and p not in (".", "..")]
    if any(p.startswith(".") for p in parts):
        return True
    try:
        rel = os.path.relpath(resolved_path, project_path)
        rel_parts = [p for p in rel.replace("\\", "/").split("/") if p and p not in (".", "..")]
        return any(p.startswith(".") for p in rel_parts)
    except ValueError:
        return False


def _looks_like_unintended_regex(pattern: str) -> bool:
    """True when pattern contains regex metacharacters likely meant literally."""
    return bool(_REGEX_META_RE.search(pattern))


_IMAGE_MIME_BY_EXT: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}
_MAX_READ_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB


@dataclass
class _DecodedText:
    """Decoded text file payload plus detected encoding and dominant line ending."""

    text_lf: str
    encoding: str
    newline: str
    is_binary: bool = False
    used_replacement: bool = False


def _detect_dominant_newline(raw_text: str) -> str:
    """Detect the dominant line ending in decoded text ('\\r\\n' or '\\n')."""
    crlf_count = raw_text.count("\r\n")
    if crlf_count == 0:
        return "\n"
    lf_only_count = raw_text.count("\n") - crlf_count
    return "\r\n" if crlf_count >= lf_only_count else "\n"


def _decode_text_bytes(raw: bytes) -> _DecodedText:
    """Decode raw bytes with BOM + UTF-8/GBK/UTF-16 fallback and EOL detection."""
    if not raw:
        return _DecodedText(text_lf="", encoding="utf-8", newline="\n")

    # 1. BOM checks first: UTF-16 legitimately contains NUL bytes.
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            decoded = raw.decode("utf-8-sig")
            return _DecodedText(
                text_lf=decoded.replace("\r\n", "\n"),
                encoding="utf-8-sig",
                newline=_detect_dominant_newline(decoded),
            )
        except UnicodeDecodeError:
            pass
    elif raw.startswith(b"\xff\xfe"):
        try:
            decoded = raw[2:].decode("utf-16-le")
            return _DecodedText(
                text_lf=decoded.replace("\r\n", "\n"),
                encoding="utf-16-le-bom",
                newline=_detect_dominant_newline(decoded),
            )
        except UnicodeDecodeError:
            pass
    elif raw.startswith(b"\xfe\xff"):
        try:
            decoded = raw[2:].decode("utf-16-be")
            return _DecodedText(
                text_lf=decoded.replace("\r\n", "\n"),
                encoding="utf-16-be-bom",
                newline=_detect_dominant_newline(decoded),
            )
        except UnicodeDecodeError:
            pass

    # 2. Reject binary files containing NUL bytes.
    if b"\x00" in raw:
        return _DecodedText(text_lf="", encoding="", newline="\n", is_binary=True)

    # 3. Text encoding fallback without BOM.
    for enc in ("utf-8", "gbk"):
        try:
            decoded = raw.decode(enc)
            return _DecodedText(
                text_lf=decoded.replace("\r\n", "\n"),
                encoding=enc,
                newline=_detect_dominant_newline(decoded),
            )
        except UnicodeDecodeError:
            continue

    decoded = raw.decode("utf-8", errors="replace")
    return _DecodedText(
        text_lf=decoded.replace("\r\n", "\n"),
        encoding="utf-8",
        newline=_detect_dominant_newline(decoded),
        used_replacement=True,
    )


def _read_text_with_meta(filepath: str) -> _DecodedText:
    """Read raw file bytes and decode text along with encoding/EOL metadata."""
    with open(filepath, "rb") as f:
        raw = f.read()
    return _decode_text_bytes(raw)


def _write_text_preserving_format(
    filepath: str, content_lf: str, encoding: str, newline: str
) -> None:
    """Write LF-normalized text back using the original encoding, BOM, and line ending."""
    dir_path = os.path.dirname(filepath)
    if dir_path:
        os.makedirs(dir_path, exist_ok=True)
    # Normalize any stray CRLF before expanding to target newline to avoid \\r\\r\\n.
    normalized = content_lf.replace("\r\n", "\n")
    out_text = normalized.replace("\n", newline) if newline != "\n" else normalized

    if encoding == "utf-8-sig":
        payload = b"\xef\xbb\xbf" + out_text.encode("utf-8")
    elif encoding == "utf-16-le-bom":
        payload = b"\xff\xfe" + out_text.encode("utf-16-le")
    elif encoding == "utf-16-be-bom":
        payload = b"\xfe\xff" + out_text.encode("utf-16-be")
    else:
        payload = out_text.encode(encoding or "utf-8")

    with open(filepath, "wb") as f:
        f.write(payload)


def _split_lines_exact(text_lf: str) -> List[str]:
    """Split LF-normalized text into lines without dropping middle blank lines."""
    if not text_lf:
        return []
    lines = text_lf.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return lines


def _format_rel_path(resolved_path: str, project_path: Optional[str]) -> str:
    """Return a display path relative to project_path when possible."""
    if not project_path or not os.path.isabs(resolved_path):
        return resolved_path
    try:
        return os.path.relpath(resolved_path, project_path)
    except ValueError:
        return os.path.basename(resolved_path)


def _read_text_for_grep(filepath: str) -> str | None:
    """Read a non-binary text file with BOM / UTF-8 / GBK / UTF-16 fallback."""
    try:
        decoded = _read_text_with_meta(filepath)
    except OSError:
        return None
    if decoded.is_binary:
        return None
    return decoded.text_lf


def _format_grep_json(output_mode: str, lines: List[str], head_limit: int, note: str = "") -> str:
    """Format grep output consistently for both ripgrep and Python fallback."""
    if output_mode == "files_with_matches":
        all_files = [line for line in lines if line.strip()]
        total = len(all_files)
        sliced = all_files[:head_limit] if head_limit and head_limit > 0 else all_files
        payload = {
            "mode": output_mode,
            "numFiles": len(sliced),
            "totalFiles": total,
            "truncated": bool(head_limit and head_limit > 0 and total > head_limit),
            "filenames": sliced,
        }
    elif output_mode == "count":
        counts = []
        for line in lines:
            if ":" in line:
                filepath, count_str = line.rsplit(":", 1)
                try:
                    counts.append({"file": filepath, "count": int(count_str.strip())})
                except ValueError:
                    continue
        total = len(counts)
        sliced = counts[:head_limit] if head_limit and head_limit > 0 else counts
        payload = {
            "mode": output_mode,
            "numFiles": len(sliced),
            "totalFiles": total,
            "truncated": bool(head_limit and head_limit > 0 and total > head_limit),
            "counts": sliced,
        }
    else:
        total = len(lines)
        sliced = lines[:head_limit] if head_limit and head_limit > 0 else lines
        content_text, byte_truncated = truncate_output("\n".join(sliced))
        payload = {
            "mode": output_mode,
            "numLines": len(sliced),
            "totalLines": total,
            "truncated": bool((head_limit and head_limit > 0 and total > head_limit) or byte_truncated),
            "content": content_text,
        }
    if note:
        payload["note"] = note
    return json.dumps(payload, ensure_ascii=False, indent=2)


class FileToolsMixin:

    async def _tool_read_file(
        self,
        file_path: str,
        start_line: int = None,
        end_line: int = None,
        show_line_numbers: bool = True,
        context: Any = None,
    ) -> str:
        """读取文本或本地图片文件（包含敏感文件审计、编码自动识别与可选行号）。"""
        if not file_path:
            return "Error: No file path provided"

        resolved_path = self._resolve_path(file_path)

        # 敏感文件检查（记录审计日志）
        is_sensitive, sensitive_reason = self._enforcer.check_sensitive_file(resolved_path)
        if is_sensitive:
            audit_logger = self._enforcer._get_audit_logger()
            if audit_logger:
                from gateway.permission_audit import AuditEvent, AuditEventType, AuditDecisionSource
                audit_logger.log_event(
                    AuditEvent(
                        event_type=AuditEventType.PERMISSION_CHECK.value,
                        tool_name='read_file',
                        target=resolved_path,
                        allowed=False,
                        decision_source=AuditDecisionSource.PATH_VIOLATION.value,
                        reason=sensitive_reason
                    )
                )
            logger.warning(f"[ToolExecutor] Sensitive file access blocked: {resolved_path} - {sensitive_reason}")

        if not os.path.exists(resolved_path):
            return f"Error: File not found: {resolved_path}"
        if os.path.isdir(resolved_path):
            return f"Error: Path is a directory, not a file: {resolved_path}"

        rel_path = _format_rel_path(resolved_path, getattr(self, "_current_project_path", None))
        ext = os.path.splitext(resolved_path)[1].lower()

        # 本地图片读取：转 base64 并通过 context.pending_images 注入本轮多模态上下文
        if ext in _IMAGE_MIME_BY_EXT:
            try:
                file_size = os.path.getsize(resolved_path)
                if file_size == 0:
                    return f"Error: Image file is empty: {resolved_path}"
                if file_size > _MAX_READ_IMAGE_BYTES:
                    mb = file_size / (1024 * 1024)
                    return (
                        f"Error: Image file too large ({mb:.1f} MB > "
                        f"{_MAX_READ_IMAGE_BYTES // (1024 * 1024)} MB limit): {resolved_path}"
                    )
                with open(resolved_path, "rb") as f:
                    raw_img = f.read()
                b64 = base64.b64encode(raw_img).decode("ascii")
                mime = _IMAGE_MIME_BY_EXT[ext]
                kb = max(1, round(len(raw_img) / 1024))
                if context is not None and hasattr(context, "pending_images"):
                    context.pending_images.append({
                        "mime": mime,
                        "base64": b64,
                        "source": "file",
                        "file_path": rel_path,
                    })
                    return (
                        f"Image loaded ({kb} KB, {mime}): {rel_path}\n"
                        f"Image has been attached to the conversation for visual inspection."
                    )
                return (
                    f"Image file ({kb} KB, {mime}): {rel_path}\n"
                    f"(No multimodal context available; image payload not attached.)"
                )
            except PermissionError:
                return f"Error: Permission denied: {resolved_path}"
            except Exception as e:
                return f"Error: Failed to read image file: {str(e)}"

        try:
            decoded = _read_text_with_meta(resolved_path)
        except FileNotFoundError:
            return f"Error: File not found: {resolved_path}"
        except PermissionError:
            return f"Error: Permission denied: {resolved_path}"
        except Exception as e:
            return f"Error: {str(e)}"

        if decoded.is_binary:
            size = os.path.getsize(resolved_path)
            return f"Error: Cannot read binary file as text: {resolved_path} ({size} bytes)"

        eol_label = "CRLF" if decoded.newline == "\r\n" else "LF"
        if not decoded.text_lf:
            return f"[File: {rel_path} | 0 lines | encoding={decoded.encoding} | eol={eol_label}]\n(empty file)"

        all_lines = _split_lines_exact(decoded.text_lf)
        total_lines = len(all_lines)

        try:
            start = max(1, int(start_line)) if start_line is not None else 1
            end = int(end_line) if end_line is not None else total_lines
        except (TypeError, ValueError):
            return f"Error: Invalid start_line/end_line: start_line={start_line}, end_line={end_line}"

        if end < start:
            return f"Error: Invalid line range: start_line ({start}) > end_line ({end})"
        if start > total_lines:
            return (
                f"[File: {rel_path} | {total_lines} lines | encoding={decoded.encoding} | eol={eol_label}]\n"
                f"(Requested start_line {start} exceeds file length of {total_lines} lines)"
            )

        end = min(end, total_lines)
        selected = all_lines[start - 1:end]

        header = f"[File: {rel_path} | lines {start}-{end} of {total_lines} | encoding={decoded.encoding} | eol={eol_label}]"
        if decoded.used_replacement:
            header += "\n[Warning: File contained invalid byte sequences; decoded with replacement characters]"

        if show_line_numbers:
            width = max(4, len(str(end)))
            body = "\n".join(
                f"{lineno:>{width}}|{line}"
                for lineno, line in enumerate(selected, start=start)
            )
        else:
            body = "\n".join(selected)

        content = f"{header}\n{body}" if body else header
        truncated, _ = truncate_output(content)
        return truncated


    async def _tool_write_file(self, file_path: str, content: str, mode: str = "write") -> str:
        """写入文件（包含敏感文件检查）"""
        if not file_path:
            return "Error: No file path provided"
        
        resolved_path = self._resolve_path(file_path)
        logger.debug(f"[ToolExecutor] write_file: input_path={file_path}, resolved_path={resolved_path}, project_path={self._current_project_path}")
        
        # 敏感文件检查
        is_sensitive, sensitive_reason = self._enforcer.check_sensitive_file(resolved_path)
        if is_sensitive:
            audit_logger = self._enforcer._get_audit_logger()
            if audit_logger:
                from gateway.permission_audit import AuditEvent, AuditEventType
                audit_logger.log_event(
                    AuditEvent(
                        event_type=AuditEventType.PERMISSION_CHECK.value,
                        tool_name='write_file',
                        target=resolved_path,
                        allowed=True,  # 权限已通过，但记录敏感操作
                        decision_source='sensitive_file_warning',
                        reason=sensitive_reason
                    )
                )
            logger.warning(f"[ToolExecutor] Writing to sensitive file: {resolved_path} - {sensitive_reason}")
        
        try:
            # 确保目录存在
            dir_path = os.path.dirname(resolved_path)
            logger.debug(f"[ToolExecutor] write_file: creating directory={dir_path}")
            os.makedirs(dir_path, exist_ok=True)
            
            write_mode = 'a' if mode == "append" else 'w'
            logger.debug(f"[ToolExecutor] write_file: opening file with mode={write_mode}")
            with open(resolved_path, write_mode, encoding='utf-8') as f:
                f.write(content)
            
            # 验证文件是否真的写入成功
            if os.path.exists(resolved_path):
                file_size = os.path.getsize(resolved_path)
                logger.debug(f"[ToolExecutor] write_file: SUCCESS - file exists, size={file_size} bytes, path={resolved_path}")
            else:
                logger.debug(f"[ToolExecutor] write_file: FAILED - file does not exist after write! path={resolved_path}")
                return f"Error: File was not created at {resolved_path}"
            
            result = f"Success: Written to {resolved_path}"
            lsp_report = await self._lsp_diagnostics_after_write(resolved_path)
            return result + lsp_report
        except Exception as e:
            logger.debug(f"[ToolExecutor] write_file: Exception - {str(e)}")
            return f"Error: {str(e)}"


    @staticmethod
    def _preview_edit_text(text: str, limit: int = 80) -> str:
        preview = text[:limit].replace("\n", "\\n")
        return f"{preview}..." if len(text) > limit else preview

    def _apply_string_edit(
        self,
        content_lf: str,
        resolved_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> Tuple[str, Optional[Dict[str, Any]], str]:
        """在内存中执行一次精确字符串替换，返回 (新文本, 摘要元数据, 错误信息)。"""
        if not old_string:
            return content_lf, None, "Error: old_string 不能为空。请提供要替换的精确文本片段。"

        old_norm = old_string.replace("\r\n", "\n")
        new_norm = new_string.replace("\r\n", "\n")

        match_count = content_lf.count(old_norm)
        if match_count == 0:
            preview = content_lf[:500]
            if len(content_lf) > 500:
                preview += "\n... (文件共 {} 行，{} 字符，仅显示前 500 字符)".format(
                    content_lf.count("\n") + 1, len(content_lf)
                )

            old_first_line = old_norm.split("\n")[0].strip() if old_norm else ""
            hint = ""
            if old_first_line:
                for i, line in enumerate(content_lf.split("\n"), 1):
                    if old_first_line[:20] in line:
                        hint = (
                            f"\n\n提示：文件中第 {i} 行包含相似内容，但缩进或空格可能不匹配。"
                            f"\n文件中的实际内容: {repr(line[:100])}"
                            f"\n你提供的 old_string: {repr(old_norm[:100])}"
                            f"\n请从 read_file 返回的行号前缀（行号|）后的实际内容精确复制（包括所有缩进和空格）。"
                        )
                        break

            return content_lf, None, (
                f"Error: 在文件中未找到 old_string（匹配次数: 0）。\n\n"
                f"文件路径: {resolved_path}\n"
                f"文件大小: {len(content_lf)} 字符, {content_lf.count(chr(10)) + 1} 行\n"
                f"搜索的文本（前 200 字符）: {repr(old_norm[:200])}\n\n"
                f"文件内容预览:\n```\n{preview}\n```"
                f"{hint}"
            )

        if match_count > 1 and not replace_all:
            positions = []
            search_start = 0
            while True:
                pos = content_lf.find(old_norm, search_start)
                if pos == -1:
                    break
                line_num = content_lf[:pos].count("\n") + 1
                context_start = max(0, pos - 30)
                context_end = min(len(content_lf), pos + len(old_norm) + 30)
                context_snippet = content_lf[context_start:context_end].replace("\n", "\\n")
                positions.append(f"  行 {line_num}: ...{repr(context_snippet[:80])}...")
                search_start = pos + 1

            positions_text = "\n".join(positions[:10])
            if len(positions) > 10:
                positions_text += f"\n  ... 还有 {len(positions) - 10} 处匹配"

            return content_lf, None, (
                f"Error: old_string 在文件中出现了 {match_count} 次，而不是唯一一次。\n\n"
                f"请选择以下方案之一:\n"
                f"1. 提供更多上下文行使 old_string 变得唯一（推荐）——在 old_string 前后各加 1-2 行\n"
                f"2. 设置 replace_all=true 替换所有 {match_count} 处匹配（仅适用于全局重命名）\n\n"
                f"匹配位置:\n{positions_text}"
            )

        first_pos = content_lf.find(old_norm)
        start_line = content_lf[:first_pos].count("\n") + 1 if first_pos >= 0 else 1

        if replace_all:
            updated = content_lf.replace(old_norm, new_norm)
            replaced_count = match_count
        else:
            updated = content_lf.replace(old_norm, new_norm, 1)
            replaced_count = 1

        meta = {
            "mode": "string",
            "start_line": start_line,
            "replaced_count": replaced_count,
            "replace_all": bool(replace_all),
            "old_preview": self._preview_edit_text(old_norm),
            "new_preview": self._preview_edit_text(new_norm),
        }
        return updated, meta, ""

    def _fuzzy_find_all(self, content: str, search_block: str, threshold: float = 0.85) -> list:
        """滑动窗口模糊匹配，返回所有候选位置及分数。"""
        def normalize_line(line: str) -> str:
            return " ".join(line.strip().split())

        search_lines = [normalize_line(l) for l in search_block.splitlines() if normalize_line(l)]
        if not search_lines:
            return []

        content_lines = _split_lines_exact(content)
        content_normalized = [normalize_line(l) for l in content_lines]
        window = len(search_lines)

        if window > len(content_lines):
            return []

        candidates = []
        for i in range(len(content_lines) - window + 1):
            window_lines = content_normalized[i:i + window]
            first_match = difflib.SequenceMatcher(None, search_lines[0], window_lines[0]).ratio()
            last_match = difflib.SequenceMatcher(None, search_lines[-1], window_lines[-1]).ratio()
            if first_match < 0.6 or last_match < 0.6:
                continue

            score = difflib.SequenceMatcher(None, search_lines, window_lines).ratio()
            if score >= threshold:
                candidates.append({
                    "start_line": i + 1,
                    "end_line": i + window,
                    "score": score,
                    "matched_content": "\n".join(content_lines[i:i + window]),
                })

        candidates.sort(key=lambda x: -x["score"])
        return candidates

    def _apply_search_replace(
        self,
        content: str,
        search_block: str,
        replace_block: str,
        replace_all: bool = False,
    ) -> tuple[str, str]:
        """应用搜索-替换块，返回 (新内容, 错误信息)。错误信息为空表示成功。"""
        if not search_block:
            return content, "Error: search_block 不能为空。请提供要替换的代码片段（含上下文）。"

        search_norm = search_block.replace("\r\n", "\n")
        replace_norm = replace_block.replace("\r\n", "\n")

        # 1. 精确匹配优先
        if search_norm in content:
            count = content.count(search_norm)
            if count == 1 or replace_all:
                return content.replace(search_norm, replace_norm), ""
            return content, (
                f"Error: search_block 在文件中出现了 {count} 次，不是唯一匹配。"
                f"请提供更多上下文使其唯一，或使用 replace_all=true。"
            )

        # 2. 模糊匹配
        candidates = self._fuzzy_find_all(content, search_norm)
        if not candidates:
            preview_lines = _split_lines_exact(content)[:20]
            preview = "\n".join(f"{i+1:4}: {line}" for i, line in enumerate(preview_lines))
            total_lines = len(_split_lines_exact(content))
            if total_lines > 20:
                preview += f"\n... (共 {total_lines} 行)"

            return content, (
                f"Error: 未找到匹配的 search_block（模糊匹配阈值 0.85）。\n\n"
                f"文件内容预览（前 20 行）:\n```\n{preview}\n```\n\n"
                f"请确保 search_block 包含足够的上下文（建议 ≥ 3 行），并从 read_file 返回的行号前缀（行号|）后复制。"
            )

        if len(candidates) == 1:
            c = candidates[0]
            had_trailing_nl = content.endswith("\n")
            content_lines = _split_lines_exact(content)
            replace_lines = _split_lines_exact(replace_norm) if replace_norm else []
            new_lines = content_lines[:c["start_line"] - 1] + replace_lines + content_lines[c["end_line"]:]
            joined = "\n".join(new_lines)
            if had_trailing_nl and joined and not joined.endswith("\n"):
                joined += "\n"
            return joined, ""

        top3 = candidates[:3]
        candidates_text = "\n".join(
            f"  候选 {i+1} (行 {c['start_line']}-{c['end_line']}, 分数 {c['score']:.2f}):\n```\n{c['matched_content'][:200]}\n```"
            for i, c in enumerate(top3)
        )
        return content, (
            f"Error: 找到 {len(candidates)} 处相似匹配，无法自动确定唯一位置。\n\n"
            f"请在 search_block 中补充更多上下文行以消除歧义。\n\n"
            f"前 3 个候选位置:\n{candidates_text}"
        )

    @staticmethod
    def _estimate_diff_start_line(before_lf: str, after_lf: str) -> int:
        diff = difflib.unified_diff(
            before_lf.splitlines(keepends=True),
            after_lf.splitlines(keepends=True),
            n=0,
        )
        for line in diff:
            if line.startswith("@@"):
                m = re.search(r"@@ -(\d+)", line)
                if m:
                    return int(m.group(1))
        return 1

    async def _tool_edit_file(
        self,
        file_path: str,
        old_string: str = "",
        new_string: str = "",
        replace_all: bool = False,
        search_block: str = "",
        replace_block: str = "",
        edits: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """编辑已存在的文件，支持单次编辑或原子批量 edits 数组，并保留原编码与换行符。"""
        if not file_path:
            return "Error: No file path provided"

        resolved_path = self._resolve_path(file_path)
        logger.debug(f"[ToolExecutor] edit_file: input_path={file_path}, resolved_path={resolved_path}")

        if not os.path.exists(resolved_path):
            return f"Error: File not found: {resolved_path}"
        if not os.path.isfile(resolved_path):
            return f"Error: Path is not a file: {resolved_path}"

        has_top_level = bool(search_block or replace_block or old_string or new_string)
        if edits is not None:
            if has_top_level:
                return "Error: 不能同时传入 edits 数组与顶层 search_block/old_string 参数。"
            if not isinstance(edits, list) or len(edits) == 0:
                return "Error: edits 必须是非空数组。"
            edit_items = edits
        elif search_block or old_string:
            edit_items = [{
                "search_block": search_block,
                "replace_block": replace_block,
                "old_string": old_string,
                "new_string": new_string,
                "replace_all": replace_all,
            }]
        else:
            return (
                "Error: 请提供 edits 数组、search_block（搜索-替换块，最推荐）或 old_string（字符串匹配）。\n\n"
                "搜索-替换块模式示例:\n"
                '  edit_file(file_path="x.py", search_block="def foo(x):\\n    return x + 1", replace_block="def foo(x):\\n    return x * 2")\n\n'
                "批量编辑模式示例:\n"
                '  edit_file(file_path="x.py", edits=[{"old_string": "a = 1", "new_string": "a = 2"}, {"old_string": "b = 1", "new_string": "b = 2"}])'
            )

        try:
            decoded = _read_text_with_meta(resolved_path)
        except FileNotFoundError:
            return f"Error: File not found: {resolved_path}"
        except PermissionError:
            return f"Error: Permission denied: {resolved_path}"
        except Exception as e:
            return f"Error: Failed to read file: {str(e)}"

        if decoded.is_binary:
            return f"Error: Cannot edit binary file: {resolved_path}"
        if decoded.used_replacement:
            return (
                f"Error: 文件无法以已知编码（UTF-8/GBK/UTF-16）无损解码，已拒绝编辑以免损坏原字节: {resolved_path}"
            )

        working_lf = decoded.text_lf
        summaries: List[Dict[str, Any]] = []

        # 原子试应用所有修改：全部成功才写回磁盘
        for idx, item in enumerate(edit_items):
            if not isinstance(item, dict):
                return f"Error: edits[{idx}] 必须是对象。"

            item_search = item.get("search_block") or ""
            item_replace = "" if item.get("replace_block") is None else str(item.get("replace_block"))
            item_old = item.get("old_string") or ""
            item_new = "" if item.get("new_string") is None else str(item.get("new_string"))
            item_replace_all = bool(item.get("replace_all", False))

            if item_search:
                before_lf = working_lf
                updated_lf, err = self._apply_search_replace(
                    working_lf, item_search, item_replace, replace_all=item_replace_all
                )
                if err:
                    return (
                        f"Error in edits[{idx}] (atomic batch aborted, file unchanged):\n{err}"
                        if len(edit_items) > 1 else err
                    )
                start_line = self._estimate_diff_start_line(before_lf, updated_lf)
                working_lf = updated_lf
                summaries.append({
                    "mode": "search/replace",
                    "start_line": start_line,
                    "replaced_count": 1,
                    "replace_all": item_replace_all,
                    "old_preview": self._preview_edit_text(item_search.replace("\r\n", "\n")),
                    "new_preview": self._preview_edit_text(item_replace.replace("\r\n", "\n")),
                })
            elif item_old:
                updated_lf, meta, err = self._apply_string_edit(
                    working_lf, resolved_path, item_old, item_new, replace_all=item_replace_all
                )
                if err:
                    return (
                        f"Error in edits[{idx}] (atomic batch aborted, file unchanged):\n{err}"
                        if len(edit_items) > 1 else err
                    )
                working_lf = updated_lf
                summaries.append(meta)
            else:
                return f"Error: edits[{idx}] 缺少有效的 search_block 或 old_string。"

        try:
            _write_text_preserving_format(
                resolved_path, working_lf, decoded.encoding, decoded.newline
            )
        except PermissionError:
            return f"Error: Permission denied when writing: {resolved_path}"
        except UnicodeEncodeError as e:
            return (
                f"Error: 新内容包含无法用原文件编码 {decoded.encoding} 表示的字符: {str(e)}"
            )
        except Exception as e:
            return f"Error: Failed to write file: {str(e)}"

        rel_path = _format_rel_path(resolved_path, getattr(self, "_current_project_path", None))
        eol_label = "CRLF" if decoded.newline == "\r\n" else "LF"

        if len(summaries) == 1:
            s = summaries[0]
            if s["mode"] == "search/replace":
                result = (
                    f"Success: 文件已编辑 (search/replace, {decoded.encoding}, {eol_label}) — {rel_path}\n"
                    f"  Line: ~{s['start_line']}\n"
                    f"  旧: {s['old_preview']}\n"
                    f"  新: {s['new_preview']}"
                )
            elif s["replaced_count"] == 1:
                result = (
                    f"Success: 文件已编辑 ({decoded.encoding}, {eol_label}) — {rel_path}\n"
                    f"  Line: {s['start_line']}\n"
                    f"  旧: {s['old_preview']}\n"
                    f"  新: {s['new_preview']}"
                )
            else:
                result = (
                    f"Success: 文件已编辑 ({decoded.encoding}, {eol_label}) — {rel_path}\n"
                    f"  Line: {s['start_line']}（首处）\n"
                    f"  替换了 {s['replaced_count']} 处匹配（replace_all=true）\n"
                    f"  旧: {s['old_preview']}\n"
                    f"  新: {s['new_preview']}"
                )
        else:
            lines_out = [
                f"Success: 文件已批量编辑（共 {len(summaries)} 项，{decoded.encoding}, {eol_label}） — {rel_path}"
            ]
            for idx, s in enumerate(summaries, 1):
                prefix = "~" if s["mode"] == "search/replace" else ""
                extra = f" ({s['replaced_count']} 处)" if s["replaced_count"] > 1 else ""
                lines_out.append(
                    f"  [{idx}] Line {prefix}{s['start_line']}{extra}: "
                    f"{s['old_preview']} -> {s['new_preview']}"
                )
            result = "\n".join(lines_out)

        lsp_report = await self._lsp_diagnostics_after_write(resolved_path)
        return result + lsp_report


    async def _tool_delete_file(self, path: str, recursive: bool = False) -> str:
        """删除文件或目录"""
        if not path:
            return "Error: No path provided"
        
        
        resolved_path = self._resolve_path(path)
        
        try:
            if os.path.isfile(resolved_path):
                os.remove(resolved_path)
                return f"Success: File deleted: {resolved_path}"
            elif os.path.isdir(resolved_path):
                if recursive:
                    shutil.rmtree(resolved_path)
                    return f"Success: Directory deleted recursively: {resolved_path}"
                else:
                    os.rmdir(resolved_path)
                    return f"Success: Directory deleted: {resolved_path}"
            else:
                return f"Error: Path not found: {resolved_path}"
        except Exception as e:
            return f"Error: {str(e)}"


    async def _tool_move_file(self, source: str, destination: str) -> str:
        """移动/重命名文件或目录"""
        if not source or not destination:
            return "Error: Source and destination paths required"
        
        
        resolved_source = self._resolve_path(source)
        resolved_destination = self._resolve_path(destination)
        
        try:
            shutil.move(resolved_source, resolved_destination)
            return f"Success: Moved from {resolved_source} to {resolved_destination}"
        except FileNotFoundError:
            return f"Error: Source not found: {resolved_source}"
        except Exception as e:
            return f"Error: {str(e)}"


    async def _tool_grep(
        self,
        pattern: str,
        path: str = None,
        glob_pattern: str = None,
        output_mode: str = "files_with_matches",
        case_insensitive: bool = False,
        show_line_numbers: bool = True,
        after_context: int = None,
        before_context: int = None,
        context: int = None,
        file_type: str = None,
        head_limit: int = 250,
        fixed_strings: bool = False,
        include_hidden: bool = False,
        no_ignore: bool = False,
        multiline: bool = False,
    ) -> str:
        """使用 ripgrep 进行文件内容搜索，不可用时自动回退到 Python 搜索。"""
        if not pattern:
            return "Error: No pattern provided"

        search_path = self._resolve_path(path) if path else self._current_project_path
        if not os.path.exists(search_path):
            return f"Error: Path not found: {search_path}"

        is_single_file = os.path.isfile(search_path)
        effective_hidden = include_hidden or is_single_file or (
            bool(path and path.strip())
            and _has_dot_segment(path, search_path, self._current_project_path)
        )
        effective_no_ignore = no_ignore or is_single_file

        rg = _resolve_rg()
        if not rg:
            try:
                return await asyncio.wait_for(
                    asyncio.to_thread(
                        self._grep_python_sync,
                        pattern,
                        search_path,
                        glob_pattern,
                        output_mode,
                        case_insensitive,
                        show_line_numbers,
                        after_context,
                        before_context,
                        context,
                        file_type,
                        head_limit,
                        fixed_strings,
                        effective_hidden,
                        effective_no_ignore,
                        multiline,
                    ),
                    timeout=_SEARCH_OUTER_TIMEOUT,
                )
            except asyncio.TimeoutError:
                return f"Error: Search timed out after {_SEARCH_OUTER_TIMEOUT:.0f}s"
            except Exception as e:
                return f"Error: {str(e)}"

        def build_rg_cmd(use_fixed: bool) -> List[str]:
            cmd = [rg]
            if output_mode == "content":
                if show_line_numbers:
                    cmd.append("-n")
                if after_context:
                    cmd.extend(["-A", str(after_context)])
                if before_context:
                    cmd.extend(["-B", str(before_context)])
                if context:
                    cmd.extend(["-C", str(context)])
            elif output_mode == "count":
                cmd.extend(["-c", "-H"])
            else:
                cmd.append("-l")

            if case_insensitive:
                cmd.append("-i")
            else:
                cmd.append("-S")

            if use_fixed:
                cmd.append("-F")
            if multiline:
                cmd.append("-U")

            cmd.extend(["--encoding", "auto"])

            if effective_hidden:
                cmd.append("--hidden")
            if effective_no_ignore:
                cmd.append("--no-ignore")

            for vcs_dir in [".git", ".svn", ".hg"]:
                cmd.extend(["--glob", f"!{vcs_dir}"])

            for gp in _split_glob_patterns(glob_pattern):
                cmd.extend(["--glob", gp])

            if file_type:
                cmd.extend(["--type", file_type])

            cmd.append("--")
            cmd.append(pattern)
            cmd.append(search_path)
            return cmd

        def run_rg(cmd: List[str]) -> subprocess.CompletedProcess:
            # rg 输出恒为 UTF-8；显式 encoding 防止中文 Windows 上 GBK 解码失败导致
            # stdout=None 被静默丢弃（表现为"文件明明有却返回 No matches found"）
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
            )

        try:
            note = ""
            result = await asyncio.to_thread(run_rg, build_rg_cmd(fixed_strings))

            if result.returncode == 2 and not fixed_strings and "regex parse error" in (result.stderr or "").lower():
                result = await asyncio.to_thread(run_rg, build_rg_cmd(True))
                note = "Matched as literal fixed string (-F) after regex parse error"
            elif result.returncode == 1 and not fixed_strings and _looks_like_unintended_regex(pattern):
                lit_result = await asyncio.to_thread(run_rg, build_rg_cmd(True))
                if lit_result.returncode == 0 and (lit_result.stdout or "").strip():
                    result = lit_result
                    note = "Matched as literal fixed string (-F) because regex matched nothing"

            if result.returncode not in (0, 1):
                return f"Error: {result.stderr}" if result.stderr else "Search failed"

            output = (result.stdout or "").strip()
            if not output:
                return "No matches found"

            lines = output.splitlines()
            return _format_grep_json(output_mode, lines, head_limit, note=note)

        except subprocess.TimeoutExpired:
            return "Error: Search timed out"
        except FileNotFoundError:
            # 极端竞争下 rg 二进制不可执行时仍回退到 Python 搜索
            return await asyncio.to_thread(
                self._grep_python_sync,
                pattern,
                search_path,
                glob_pattern,
                output_mode,
                case_insensitive,
                show_line_numbers,
                after_context,
                before_context,
                context,
                file_type,
                head_limit,
                fixed_strings,
                effective_hidden,
                effective_no_ignore,
                multiline,
            )
        except Exception as e:
            return f"Error: {str(e)}"

    def _grep_python_sync(
        self,
        pattern: str,
        search_path: str,
        glob_pattern: str,
        output_mode: str,
        case_insensitive: bool,
        show_line_numbers: bool,
        after_context: int,
        before_context: int,
        context: int,
        file_type: str,
        head_limit: int,
        fixed_strings: bool,
        include_hidden: bool,
        no_ignore: bool,
        multiline: bool,
    ) -> str:
        """Pure-Python fallback for grep when ripgrep is unavailable."""
        deadline = time.monotonic() + _SEARCH_TIME_BUDGET
        smart_ignore = case_insensitive or not any(ch.isupper() for ch in pattern)
        flags = re.IGNORECASE if smart_ignore else 0
        if multiline:
            flags |= re.MULTILINE

        note = ""
        use_fixed = fixed_strings
        try:
            regex = re.compile(re.escape(pattern) if use_fixed else pattern, flags)
        except re.error:
            regex = re.compile(re.escape(pattern), flags)
            use_fixed = True
            note = "Matched as literal fixed string after regex parse error"

        globs = _split_glob_patterns(glob_pattern)
        type_exts = _GREP_TYPE_EXTS.get((file_type or "").lower()) if file_type else None
        if file_type and type_exts is None:
            return f"Error: unrecognized file type: {file_type}"

        def matches_filters(rel_path: str, filename: str) -> bool:
            if type_exts and os.path.splitext(filename)[1].lower() not in type_exts:
                return False
            if globs:
                matched_any = False
                for g in globs:
                    if "/" in g.strip("/"):
                        if _glob_match(rel_path, g):
                            matched_any = True
                            break
                    elif fnmatch.fnmatch(filename, g.replace("**/", "")):
                        matched_any = True
                        break
                if not matched_any:
                    return False
            return True

        candidate_files: List[str] = []
        if os.path.isfile(search_path):
            candidate_files.append(search_path)
        else:
            for root, dirs, files in os.walk(search_path):
                if time.monotonic() > deadline:
                    return "Error: Search timed out"
                dirs[:] = [
                    d for d in dirs
                    if d not in (".git", ".svn", ".hg")
                    and (include_hidden or not d.startswith("."))
                    and (no_ignore or d.lower() not in _SEARCH_SKIP_DIRS)
                ]
                for filename in sorted(files):
                    if not include_hidden and filename.startswith("."):
                        continue
                    ext = os.path.splitext(filename)[1].lower()
                    if ext in _SEARCH_SKIP_EXTS:
                        continue
                    full = os.path.join(root, filename)
                    rel = os.path.relpath(full, search_path)
                    if matches_filters(rel, filename):
                        candidate_files.append(full)

        def run_scan(active_regex: re.Pattern) -> tuple[List[str], bool]:
            out_lines: List[str] = []
            for fpath in candidate_files:
                if time.monotonic() > deadline:
                    return out_lines, True
                text = _read_text_for_grep(fpath)
                if text is None:
                    continue
                if multiline:
                    matches = list(active_regex.finditer(text))
                    if not matches:
                        continue
                    if output_mode == "files_with_matches":
                        out_lines.append(fpath)
                    elif output_mode == "count":
                        out_lines.append(f"{fpath}:{len(matches)}")
                    else:
                        file_lines = text.splitlines()
                        hit_line_nums = sorted({text[:m.start()].count("\n") + 1 for m in matches})
                        for ln in hit_line_nums:
                            content_line = file_lines[ln - 1] if ln - 1 < len(file_lines) else ""
                            prefix = f"{fpath}:{ln}:" if show_line_numbers else f"{fpath}:"
                            out_lines.append(f"{prefix}{content_line}")
                    continue

                file_lines = text.splitlines()
                matched_indices = [idx for idx, line in enumerate(file_lines) if active_regex.search(line)]
                if not matched_indices:
                    continue
                if output_mode == "files_with_matches":
                    out_lines.append(fpath)
                elif output_mode == "count":
                    out_lines.append(f"{fpath}:{len(matched_indices)}")
                else:
                    ctx_b = context if context is not None else (before_context or 0)
                    ctx_a = context if context is not None else (after_context or 0)
                    matched_set = set(matched_indices)
                    emitted: set[int] = set()
                    for idx in matched_indices:
                        lo = max(0, idx - ctx_b)
                        hi = min(len(file_lines) - 1, idx + ctx_a)
                        for j in range(lo, hi + 1):
                            if j in emitted:
                                continue
                            emitted.add(j)
                            sep = ":" if j in matched_set else "-"
                            if show_line_numbers:
                                out_lines.append(f"{fpath}:{j + 1}{sep}{file_lines[j]}")
                            else:
                                out_lines.append(f"{fpath}{sep}{file_lines[j]}")
            return out_lines, False

        out_lines, timed_out = run_scan(regex)
        if timed_out and not out_lines:
            return "Error: Search timed out"
        if not out_lines and not use_fixed and _looks_like_unintended_regex(pattern):
            lit_regex = re.compile(re.escape(pattern), flags)
            lit_lines, lit_timed_out = run_scan(lit_regex)
            if lit_lines:
                out_lines = lit_lines
                note = "Matched as literal fixed string because regex matched nothing"
            elif lit_timed_out:
                return "Error: Search timed out"

        if not out_lines:
            return "No matches found"
        return _format_grep_json(output_mode, out_lines, head_limit, note=note)


    async def _tool_glob(self, pattern: str, path: str = None) -> str:
        """使用 glob 模式匹配查找文件"""
        if not pattern:
            return "Error: No pattern provided"
        
        import fnmatch
        
        search_path = self._resolve_path(path) if path else self._current_project_path
        
        if not os.path.exists(search_path):
            return f"Error: Directory does not exist: {search_path}"
        
        matches = []
        
        try:
            pat = pattern.replace('\\', '/')
            # A pattern carrying a directory segment is matched against the path
            # relative to the search root; a bare file-name pattern keeps
            # matching the name at any depth, which is how `*.py` is used.
            match_rel = '/' in pat.strip('/')
            
            for root, dirs, files in os.walk(search_path):
                dirs[:] = [d for d in dirs if not d.startswith('.') and d not in 
                          ['node_modules', '__pycache__', '.git', 'venv', 'dist', 'build']]
                
                for filename in files:
                    full = os.path.join(root, filename)
                    if match_rel:
                        if _glob_match(os.path.relpath(full, search_path), pat):
                            matches.append(full)
                    elif fnmatch.fnmatch(filename, pat.replace('**/', '')):
                        matches.append(full)
            
            matches.sort(key=lambda x: os.path.getmtime(x) if os.path.exists(x) else 0, reverse=True)
            
            max_results = 100
            truncated = len(matches) > max_results
            if truncated:
                matches = matches[:max_results]
            
            return json.dumps({
                "numFiles": len(matches),
                "filenames": matches,
                "truncated": truncated
            }, ensure_ascii=False, indent=2)
        
        except Exception as e:
            return f"Error: {str(e)}"


    async def _tool_ls(self, path: str, ignore: List[str] = None) -> str:
        """列出目录内容"""
        if not path:
            return "Error: No path provided"
        
        import fnmatch
        
        resolved_path = self._resolve_path(path)
        
        if not os.path.exists(resolved_path):
            return f"Error: Path does not exist: {resolved_path}"
        
        if not os.path.isdir(resolved_path):
            return f"Error: Path is not a directory: {resolved_path}"
        
        ignore_patterns = ignore or []
        
        try:
            entries = []
            
            for entry in os.listdir(resolved_path):
                should_ignore = False
                for pattern in ignore_patterns:
                    if fnmatch.fnmatch(entry, pattern):
                        should_ignore = True
                        break
                
                if not should_ignore:
                    full_path = os.path.join(resolved_path, entry)
                    is_dir = os.path.isdir(full_path)
                    entries.append({
                        "name": entry,
                        "type": "directory" if is_dir else "file",
                        "path": full_path
                    })
            
            entries.sort(key=lambda x: (x["type"] == "file", x["name"].lower()))
            
            return json.dumps({
                "path": resolved_path,
                "entries": entries,
                "count": len(entries)
            }, ensure_ascii=False, indent=2)
        
        except PermissionError:
            return "Error: Permission denied"
        except Exception as e:
            return f"Error: {str(e)}"
