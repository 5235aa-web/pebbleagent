"""Network fetch and download tools."""

import asyncio
import logging
import os
import re
from typing import List

import httpx

from ..truncation_manager import truncate_output

logger = logging.getLogger(__name__)



def _sanitize_download_filename(raw: str) -> str:
    """净化下载文件名，返回安全的相对路径（'/' 分隔，可含子目录）；非法输入返回 ""。

    拒绝：空、'.'/'..' 段、含 ':' 的段（盘符/ADS）、控制字符、Windows 保留设备名、
    前导 '/'（Unix 绝对路径/UNC）。
    """
    name = (raw or "").strip().replace("\\", "/")
    if not name or name.startswith("/"):
        return ""
    parts: List[str] = []
    for seg in name.split("/"):
        if seg in ("", "."):
            continue
        if seg == ".." or ":" in seg:
            return ""
        if any(ord(ch) < 32 for ch in seg):
            return ""
        stem = seg.split(".")[0].strip().upper()
        if stem in _WINDOWS_RESERVED_STEMS:
            return ""
        parts.append(seg)
    return "/".join(parts)


_WINDOWS_RESERVED_STEMS = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}



class WebToolsMixin:

    async def _tool_fetch_url(self, url: str, mode: str = "auto", timeout: int = 30) -> str:
        """抓取网页内容。

        mode:
          auto - 按 Content-Type 决定（text/html 剥标签，其余原样返回）
          text - 强制剥标签，返回可读正文
          raw  - 强制返回原始响应体
        """
        if not url:
            return "Error: No URL provided"

        if not url.startswith(("http://", "https://")):
            return "Error: URL must start with http:// or https://"

        if mode not in ("auto", "text", "raw"):
            return f"Error: Invalid mode {mode!r}; expected auto, text or raw"

        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                resp = await client.get(
                    url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                )
                raw_text = resp.text
                content_type = resp.headers.get("content-type", "").lower()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"[ToolExecutor] Fetch error: {e}")
            return f"Error: Failed to fetch URL: {e}"

        resolved = mode
        if resolved == "auto":
            is_html = "text/html" in content_type or "application/xhtml" in content_type
            resolved = "text" if is_html else "raw"

        if resolved == "raw":
            return truncate_output(raw_text)[0]

        # 剥标签：仅在 HTML 上执行，避免破坏 JSON / 纯文本里的 '<'
        text_only = re.sub(r'<[^>]+>', '\n', raw_text)
        lines = [l.strip() for l in text_only.split('\n') if l.strip()]
        clean_text = '\n'.join(lines[:500])
        truncated, _ = truncate_output(clean_text)
        return "\n".join([
            f"## URL: {url}",
            "(Fetched via httpx)",
            "",
            "### Page Content:",
            truncated,
        ])



    async def _tool_browser_download(self, url: str, filename: str = "") -> str:
        """
        通过 httpx 下载文件
        
        文件直接保存到 agent 工作区文件夹。
        """
        if not url:
            return "Error: No URL provided"
        
        # 解析保存路径：工作区文件夹
        from urllib.parse import urlparse, unquote
        if not filename:
            parsed = urlparse(url)
            path_part = unquote(parsed.path.split('/')[-1] or 'download')
            filename = path_part if path_part else 'download'
        
        # 净化文件名（拒绝路径逃逸 / 非法字符 / Windows 保留名；允许安全子目录）
        safe_name = _sanitize_download_filename(filename)
        if not safe_name:
            return f"Error: Invalid filename: {filename!r}"
        
        save_path = os.path.join(self._current_project_path, safe_name)
        # 边界兜底校验（realpath/commonpath，与 PathBoundaryChecker 一致）
        from ..tool_permission import PathBoundaryChecker
        allowed_path, path_reason = PathBoundaryChecker.check_path_boundary(
            save_path, self._current_project_path
        )
        if not allowed_path:
            return f"Error: Download path rejected: {path_reason}"
        
        try:
            async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                resp = await client.get(url)
            # 根据 Content-Type 推断扩展名
            content_type = resp.headers.get("content-type", "")
            ext_map = {
                "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
                "image/webp": ".webp", "image/svg+xml": ".svg",
                "application/pdf": ".pdf", "application/zip": ".zip",
                "text/html": ".html", "text/plain": ".txt",
                "application/json": ".json",
            }
            if not os.path.splitext(safe_name)[1]:
                for mime, ext in ext_map.items():
                    if mime in content_type:
                        safe_name += ext
                        break
                else:
                    safe_name += ".bin"
                save_path = os.path.join(self._current_project_path, safe_name)
                # 防御性复检（追加扩展名不改变目录，理论安全；保留兜底）
                allowed_path2, path_reason2 = PathBoundaryChecker.check_path_boundary(
                    save_path, self._current_project_path
                )
                if not allowed_path2:
                    return f"Error: Download path rejected: {path_reason2}"
            os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
            with open(save_path, 'wb') as f:
                f.write(resp.content)
            file_size = len(resp.content)
            return (
                f"Download completed.\n"
                f"File: {safe_name}\n"
                f"URL: {url}\n"
                f"Save path: {save_path}\n"
                f"Size: {file_size} bytes\n"
                f"Status: completed"
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"[ToolExecutor] Download error: {e}")
            return f"Error: Download failed: {e}"
