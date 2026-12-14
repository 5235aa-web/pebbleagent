"""Built-in embedded browser tools routed to the desktop WebView2 panel."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from ..truncation_manager import truncate_output

logger = logging.getLogger(__name__)

_SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q={q}&hl=en",
    "bing": "https://www.bing.com/search?q={q}&count=10&setmkt=en-US&setlang=en&cc=US",
    "duckduckgo": "https://duckduckgo.com/?q={q}",
}

_SNAPSHOT_DEFAULT_LIMIT = 120
_SNAPSHOT_DEFAULT_TEXT = 12000


def _build_snapshot_js(
    offset: int = 0,
    limit: int = _SNAPSHOT_DEFAULT_LIMIT,
    text_offset: int = 0,
    max_text: int = _SNAPSHOT_DEFAULT_TEXT,
) -> str:
    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(int(limit), 300))
    safe_text_offset = max(0, int(text_offset))
    safe_max_text = max(200, min(int(max_text), 40000))
    return f"""(() => {{
  const MAX_REFS = 300;
  const OFFSET = {safe_offset};
  const LIMIT = {safe_limit};
  const TEXT_OFFSET = {safe_text_offset};
  const MAX_TEXT = {safe_max_text};
  const isVisible = (el) => {{
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 1 && rect.height > 1;
  }};
  document.querySelectorAll('[data-pebble-ref]').forEach(el => el.removeAttribute('data-pebble-ref'));
  const selector = 'a[href], button, input, textarea, select, [role="button"], [role="link"], [role="textbox"], [contenteditable="true"]';
  const nodes = Array.from(document.querySelectorAll(selector));
  const allElements = [];
  let ref = 1;
  for (const el of nodes) {{
    if (ref > MAX_REFS) break;
    if (!isVisible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && type === 'hidden') continue;
    const text = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('value') || '').replace(/\\s+/g, ' ').trim().slice(0, 120);
    const href = tag === 'a' ? (el.href || el.getAttribute('href') || '').slice(0, 300) : '';
    const placeholder = (el.getAttribute('placeholder') || '').slice(0, 80);
    const val = (tag === 'input' || tag === 'textarea' || tag === 'select') ? String(el.value || '').slice(0, 100) : '';
    if (tag === 'a' && !text && !href) continue;
    let options = undefined;
    if (tag === 'select' && el.options) {{
      options = Array.from(el.options).slice(0, 15).map(opt => ({{
        value: String(opt.value || '').slice(0, 60),
        text: String(opt.text || '').replace(/\\s+/g, ' ').trim().slice(0, 60),
        selected: !!opt.selected,
      }}));
    }}
    el.setAttribute('data-pebble-ref', String(ref));
    const entry = {{ ref, tag, type, text, href, placeholder, value: val }};
    if (options) entry.options = options;
    allElements.push(entry);
    ref++;
  }}
  const bodyText = ((document.body && document.body.innerText) || '').replace(/\\n{{3,}}/g, '\\n\\n').trim();
  const lower = bodyText.toLowerCase();
  const hasCaptcha = Boolean(
    document.querySelector('[data-testid="anomaly-modal"], #challenge-form, .g-recaptcha, .h-captcha, iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"]')
    || location.href.includes('google.com/sorry')
    || lower.includes('unusual traffic from your computer network')
    || lower.includes('unfortunately, bots use duckduckgo too')
    || lower.includes('select all squares containing')
    || lower.includes('verify you are human')
    || lower.includes('请完成以下挑战')
  );
  return {{
    url: location.href,
    title: document.title || '',
    captcha: hasCaptcha,
    viewport: {{
      cssWidth: window.innerWidth || 0,
      cssHeight: window.innerHeight || 0,
      dpr: window.devicePixelRatio || 1,
    }},
    totalElements: allElements.length,
    elementOffset: OFFSET,
    elements: allElements.slice(OFFSET, OFFSET + LIMIT),
    textLength: bodyText.length,
    textOffset: TEXT_OFFSET,
    text: bodyText.slice(TEXT_OFFSET, TEXT_OFFSET + MAX_TEXT),
  }};
}})()"""

_SEARCH_EXTRACT_JS = r"""(() => {
  const results = [];
  const seen = new Set();
  const add = (title, url, snippet) => {
    title = (title || '').replace(/\s+/g, ' ').trim();
    url = (url || '').trim();
    snippet = (snippet || '').replace(/\s+/g, ' ').trim();
    if (!title || !url || !/^https?:/i.test(url)) return;
    const norm = url.replace(/\/+$/, '').toLowerCase();
    if (seen.has(norm)) return;
    seen.add(norm);
    results.push({ title: title.slice(0, 200), url: url.slice(0, 500), snippet: snippet.slice(0, 400) });
  };

  // Bing results
  document.querySelectorAll('li.b_algo').forEach(li => {
    const a = li.querySelector('h2 a[href], a[href]');
    const p = li.querySelector('.b_caption p, p');
    if (a) add(a.innerText, a.href, p ? p.innerText : '');
  });

  // Google results
  if (results.length === 0) {
    document.querySelectorAll('#search .g, #rso .MjjYud').forEach(box => {
      const h3 = box.querySelector('h3');
      const a = h3 ? (h3.closest('a[href]') || box.querySelector('a[href]')) : box.querySelector('a[href]');
      const snip = box.querySelector('.VwiC3b, [data-sncf], .yXK7lf');
      if (a && h3) add(h3.innerText, a.href, snip ? snip.innerText : '');
    });
  }

  // DuckDuckGo results
  if (results.length === 0) {
    document.querySelectorAll('article[data-testid="result"], .result').forEach(art => {
      const a = art.querySelector('a[data-testid="result-title-a"], a.result__a, h2 a[href]');
      const snip = art.querySelector('[data-result="snippet"], .result__snippet');
      if (a) add(a.innerText, a.href, snip ? snip.innerText : '');
    });
  }

  return results.slice(0, 12);
})()"""


def _format_snapshot(
    snap: Any,
    search_results: Optional[List[Dict[str, Any]]] = None,
    tab_id: Optional[str] = None,
) -> str:
    if not isinstance(snap, dict):
        return f"## Browser State\n{snap}"

    url = str(snap.get("url") or "")
    title = str(snap.get("title") or "")
    captcha = bool(snap.get("captcha"))
    elements = snap.get("elements") or []
    total_elements = int(snap.get("totalElements") or len(elements))
    elem_offset = int(snap.get("elementOffset") or 0)
    text = str(snap.get("text") or "")
    text_length = int(snap.get("textLength") or len(text))
    text_offset = int(snap.get("textOffset") or 0)
    viewport = snap.get("viewport")

    parts: List[str] = []
    if title:
        parts.append(f"## Page: {title}")
    if tab_id:
        parts.append(f"Tab: {tab_id}")
    if url:
        parts.append(f"URL: {url}")
    if isinstance(viewport, dict) and viewport.get("cssWidth"):
        parts.append(
            f"Viewport (CSS px): {viewport.get('cssWidth')}x{viewport.get('cssHeight')} (DPR: {viewport.get('dpr', 1)})"
        )

    if captcha:
        parts.append(
            "\n[!] CAPTCHA / Human verification detected on this page. "
            "Ask the user to open the embedded browser panel (globe icon in the chat header) "
            "to complete the check manually, or try another search engine/URL."
        )

    if search_results:
        parts.append(f"\n### Search Results ({len(search_results)}):")
        for i, item in enumerate(search_results, 1):
            parts.append(f"{i}. **{item.get('title', '')}**")
            if item.get("snippet"):
                parts.append(f"   {item['snippet']}")
            parts.append(f"   {item.get('url', '')}")

    if elements:
        start_num = elem_offset + 1
        end_num = elem_offset + len(elements)
        parts.append(f"\n### Interactive Elements ({start_num}-{end_num} of {total_elements}):")
        for el in elements:
            ref = el.get("ref")
            tag = el.get("tag", "")
            etype = el.get("type", "")
            label = f"{tag}[{etype}]" if etype else tag
            desc = el.get("text") or el.get("placeholder") or el.get("value") or ""
            href = el.get("href") or ""
            line = f"[{ref}] {label}"
            if desc:
                line += f' "{desc}"'
            if href:
                line += f" -> {href}"
            options = el.get("options")
            if isinstance(options, list) and options:
                opts_preview = ", ".join(
                    f"{'*' if o.get('selected') else ''}{o.get('value', '')}({o.get('text', '')})"
                    for o in options[:10]
                )
                more = ", ..." if len(options) > 10 else ""
                line += f" [options: {opts_preview}{more}]"
            parts.append(line)
        if total_elements > end_num:
            parts.append(
                f"... ({total_elements - end_num} more elements; call browser_snapshot(offset={end_num}) to view next batch)"
            )

    if text:
        truncated, _ = truncate_output(text)
        parts.append(f"\n### Visible Text:\n{truncated}")
        text_end = text_offset + len(text)
        if text_length > text_end:
            parts.append(
                f"... (showing text {text_offset}-{text_end} of {text_length} chars; call browser_snapshot(text_offset={text_end}) for more)"
            )

    runtime_errors = snap.get("runtimeErrors")
    if isinstance(runtime_errors, dict) and runtime_errors.get("entries"):
        parts.append(f"\n{_format_runtime_logs(runtime_errors, heading_prefix='Runtime Errors', only_new_label=True)}")

    return "\n".join(parts)


def _format_log_entry_line(entry: Dict[str, Any]) -> str:
    kind = str(entry.get("kind") or "console")
    level = str(entry.get("level") or "error")
    msg = str(entry.get("message") or "").strip()
    url = str(entry.get("url") or "").strip()
    method = str(entry.get("method") or "").strip()
    res_type = str(entry.get("resourceType") or entry.get("resource_type") or "").strip()
    line = entry.get("line")
    col = entry.get("column")

    tag = f"[{kind}]" if kind == "network" or kind == "exception" else f"[{kind}:{level}]"
    if kind == "network":
        req_part = f"{method} {url}".strip() if (method or url) else ""
        type_part = f" ({res_type})" if res_type else ""
        detail = f"{msg} — {req_part}{type_part}".strip(" —")
        return f"- {tag} {detail}"

    loc = ""
    if url:
        loc = url
        if isinstance(line, int) and line > 0:
            loc += f":{line}"
            if isinstance(col, int) and col > 0:
                loc += f":{col}"
    return f"- {tag} {msg}" + (f" ({loc})" if loc else "")


def _format_runtime_logs(
    logs_data: Dict[str, Any],
    *,
    heading_prefix: str = "Browser Runtime Logs",
    only_new_label: bool = False,
) -> str:
    entries = logs_data.get("entries") or []
    count = len(entries)
    suffix = " new" if only_new_label else ""
    lines = [f"### {heading_prefix} ({count}{suffix}):"]
    for item in entries:
        if isinstance(item, dict):
            lines.append(_format_log_entry_line(item))
    total_buf = int(logs_data.get("totalBuffered") or logs_data.get("total_buffered") or count)
    if only_new_label and total_buf > count:
        lines.append(f"... ({total_buf} total buffered; call browser(action='logs') to inspect all)")
    return "\n".join(lines)


_NAMED_KEYS: Dict[str, tuple[str, str, int, str]] = {
    "escape": ("Escape", "Escape", 27, ""),
    "esc": ("Escape", "Escape", 27, ""),
    "tab": ("Tab", "Tab", 9, ""),
    "enter": ("Enter", "Enter", 13, "\r"),
    "return": ("Enter", "Enter", 13, "\r"),
    "backspace": ("Backspace", "Backspace", 8, ""),
    "delete": ("Delete", "Delete", 46, ""),
    "del": ("Delete", "Delete", 46, ""),
    "insert": ("Insert", "Insert", 45, ""),
    "space": (" ", "Space", 32, " "),
    "arrowup": ("ArrowUp", "ArrowUp", 38, ""),
    "up": ("ArrowUp", "ArrowUp", 38, ""),
    "arrowdown": ("ArrowDown", "ArrowDown", 40, ""),
    "down": ("ArrowDown", "ArrowDown", 40, ""),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37, ""),
    "left": ("ArrowLeft", "ArrowLeft", 37, ""),
    "arrowright": ("ArrowRight", "ArrowRight", 39, ""),
    "right": ("ArrowRight", "ArrowRight", 39, ""),
    "pageup": ("PageUp", "PageUp", 33, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""),
    "home": ("Home", "Home", 36, ""),
    "end": ("End", "End", 35, ""),
    **{f"f{i}": (f"F{i}", f"F{i}", 111 + i, "") for i in range(1, 13)},
}

_MODIFIER_BITS = {
    "alt": 1,
    "ctrl": 2,
    "control": 2,
    "meta": 4,
    "cmd": 4,
    "win": 4,
    "shift": 8,
}

_CTRL_EDIT_COMMANDS = {
    "a": "selectAll",
    "c": "copy",
    "x": "cut",
    "z": "undo",
    "y": "redo",
}


def _parse_key_spec(key_spec: str) -> Dict[str, Any]:
    """Parse a key or shortcut combo (e.g. 'Escape', 'Ctrl+A', 'Shift+Tab') into CDP params."""
    raw = (key_spec or "").strip()
    if not raw:
        raise ValueError("Key cannot be empty")
    tokens = [t.strip() for t in raw.split("+") if t.strip()]
    if not tokens:
        raise ValueError(f"Invalid key specification: {key_spec!r}")

    modifiers = 0
    for mod in tokens[:-1]:
        bit = _MODIFIER_BITS.get(mod.lower())
        if bit is None:
            raise ValueError(f"Unsupported modifier {mod!r} in {key_spec!r}")
        modifiers |= bit

    main = tokens[-1]
    lower = main.lower()
    if lower in _NAMED_KEYS:
        key_val, code_val, vk, text_val = _NAMED_KEYS[lower]
    elif len(main) == 1:
        ch = main
        upper = ch.upper()
        if "A" <= upper <= "Z":
            vk = ord(upper)
            code_val = f"Key{upper}"
            key_val = upper if (modifiers & 8) else ch
        elif "0" <= ch <= "9":
            vk = ord(ch)
            code_val = f"Digit{ch}"
            key_val = ch
        else:
            vk = ord(upper)
            code_val = ""
            key_val = ch
        text_val = "" if (modifiers & (1 | 2 | 4)) else key_val
    else:
        raise ValueError(f"Unsupported key {main!r}")

    payload: Dict[str, Any] = {
        "key": key_val,
        "windowsVirtualKeyCode": vk,
        "nativeVirtualKeyCode": vk,
        "modifiers": modifiers,
    }
    if code_val:
        payload["code"] = code_val
    if text_val and not (modifiers & (1 | 2 | 4)):
        payload["text"] = text_val
        payload["unmodifiedText"] = text_val
    if modifiers == 2 and lower in _CTRL_EDIT_COMMANDS:
        payload["commands"] = [_CTRL_EDIT_COMMANDS[lower]]
    return payload


def _resolve_target_selector(ref: Optional[int], selector: str) -> Optional[str]:
    if ref is not None:
        return f'[data-pebble-ref="{int(ref)}"]'
    sel = (selector or "").strip()
    return sel or None


def _format_tabs(info: Any) -> str:
    if not isinstance(info, dict):
        return f"## Browser Tabs\n{info}"
    active = str(info.get("activeTabId") or "")
    tabs = info.get("tabs") or []
    lines = [f"## Browser Tabs ({len(tabs)}, active: {active or 'none'})"]
    for t in tabs:
        tid = str(t.get("tabId") or "")
        mark = "*" if tid == active else " "
        title = str(t.get("title") or "").strip() or "Untitled"
        url = str(t.get("url") or "")
        lines.append(f"[{mark}] {tid}: {title} — {url}")
    return "\n".join(lines)


async def _call_bridge(action: str, params: Optional[Dict[str, Any]] = None) -> Any:
    from gateway.browser_bridge import call_browser
    return await call_browser(action, params)


class BrowserToolsMixin:
    """Embedded WebView2 browser tools (multi-tab + visual screenshot)."""

    async def _eval_in_tab(self, script: str, tab_id: Optional[str] = None) -> Any:
        params: Dict[str, Any] = {"script": script}
        if tab_id:
            params["tab_id"] = tab_id
        return await _call_bridge("eval", params)

    async def _cdp_in_tab(
        self, method: str, cdp_params: Dict[str, Any], tab_id: Optional[str] = None
    ) -> Any:
        params: Dict[str, Any] = {"method": method, "params": cdp_params}
        if tab_id:
            params["tab_id"] = tab_id
        return await _call_bridge("cdp", params)

    async def _fetch_tab_logs(
        self,
        tab_id: Optional[str] = None,
        only_new: bool = True,
        include_warnings: bool = False,
        clear: bool = False,
        limit: int = 20,
    ) -> Optional[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "only_new": bool(only_new),
            "include_warnings": bool(include_warnings),
            "clear": bool(clear),
            "limit": max(1, min(int(limit), 150)),
        }
        if tab_id:
            params["tab_id"] = tab_id
        try:
            res = await _call_bridge("get_logs", params)
            return res if isinstance(res, dict) else None
        except asyncio.CancelledError:
            raise
        except Exception:
            return None

    async def _browser_snapshot_data(
        self,
        tab_id: Optional[str] = None,
        offset: int = 0,
        limit: int = _SNAPSHOT_DEFAULT_LIMIT,
        text_offset: int = 0,
        max_text: int = _SNAPSHOT_DEFAULT_TEXT,
        include_logs: bool = True,
    ) -> Any:
        script = _build_snapshot_js(
            offset=offset,
            limit=limit,
            text_offset=text_offset,
            max_text=max_text,
        )
        snap = await self._eval_in_tab(script, tab_id=tab_id)
        if include_logs and isinstance(snap, dict):
            logs_data = await self._fetch_tab_logs(
                tab_id=tab_id,
                only_new=True,
                include_warnings=False,
                limit=15,
            )
            if isinstance(logs_data, dict) and logs_data.get("entries"):
                snap["runtimeErrors"] = logs_data
        return snap

    async def _resolve_css_point(
        self,
        ref: Optional[int] = None,
        selector: str = "",
        x: Optional[float] = None,
        y: Optional[float] = None,
        coordinate_space: str = "css",
        tab_id: Optional[str] = None,
    ) -> tuple[float, float]:
        if x is not None or y is not None:
            if x is None or y is None:
                raise ValueError("Both 'x' and 'y' must be provided together")
            fx, fy = float(x), float(y)
            if not (math.isfinite(fx) and math.isfinite(fy)):
                raise ValueError("Coordinates 'x' and 'y' must be finite numbers")
            space = (coordinate_space or "css").strip().lower()
            if space == "image":
                vp = await self._eval_in_tab(
                    "({ dpr: window.devicePixelRatio || 1 })", tab_id=tab_id
                )
                dpr = float(vp.get("dpr", 1)) if isinstance(vp, dict) else 1.0
                if dpr <= 0:
                    dpr = 1.0
                return fx / dpr, fy / dpr
            if space != "css":
                raise ValueError(f"Unsupported coordinate_space {coordinate_space!r}; expected 'css' or 'image'")
            return fx, fy

        target_sel = _resolve_target_selector(ref, selector)
        if not target_sel:
            raise ValueError("Provide 'ref', 'selector', or both 'x' and 'y'")
        script = f"""(() => {{
  const el = document.querySelector({json.dumps(target_sel)});
  if (!el) return {{ ok: false, error: 'Element not found: ' + {json.dumps(target_sel)} }};
  el.scrollIntoView({{ block: 'center', inline: 'nearest' }});
  const r = el.getBoundingClientRect();
  if (!r || (r.width <= 0 && r.height <= 0)) {{
    return {{ ok: false, error: 'Element has zero visible size: ' + {json.dumps(target_sel)} }};
  }}
  return {{ ok: true, x: r.left + r.width / 2, y: r.top + r.height / 2 }};
}})()"""
        res = await self._eval_in_tab(script, tab_id=tab_id)
        if not isinstance(res, dict) or not res.get("ok"):
            err = res.get("error", "Failed to locate element") if isinstance(res, dict) else "Failed to locate element"
            raise ValueError(str(err))
        return float(res["x"]), float(res["y"])

    async def _search_single_engine(
        self, eng: str, encoded_query: str, tab_id: Optional[str] = None
    ) -> tuple[Any, List[Dict[str, Any]], str, bool, Optional[str]]:
        target_url = _SEARCH_ENGINES[eng].format(q=encoded_query)
        nav_params: Dict[str, Any] = {"url": target_url, "wait_ms": 900}
        if tab_id:
            nav_params["tab_id"] = tab_id
        nav_info = await _call_bridge("navigate", nav_params)
        resolved_tab = (nav_info.get("tabId") if isinstance(nav_info, dict) else None) or tab_id

        eval_params: Dict[str, Any] = {"script": _SEARCH_EXTRACT_JS}
        if resolved_tab:
            eval_params["tab_id"] = resolved_tab
        results = await _call_bridge("eval", eval_params)
        snap = await self._browser_snapshot_data(tab_id=resolved_tab, include_logs=False)
        parsed = results if isinstance(results, list) else []

        if not isinstance(snap, dict):
            return snap, parsed, "invalid page snapshot", False, resolved_tab

        cur_url = str(snap.get("url") or "").lower()
        body_text = str(snap.get("text") or "").strip()
        if cur_url.startswith(("chrome-error://", "edge-error://", "about:neterror")):
            return snap, parsed, "page load error", False, resolved_tab
        if snap.get("captcha") or "google.com/sorry" in cur_url:
            snap = {**snap, "captcha": True}
            return snap, parsed, "CAPTCHA / human verification detected", True, resolved_tab
        if "consent.google." in cur_url:
            return snap, parsed, "consent gate", False, resolved_tab
        if not parsed and not body_text:
            return snap, parsed, "empty page", False, resolved_tab
        if not parsed:
            return snap, parsed, "no structured results extracted", False, resolved_tab
        return snap, parsed, "", False, resolved_tab

    async def _tool_browser_search(
        self, query: str, engine: str = "google", tab_id: Optional[str] = None
    ) -> str:
        """Search the web via the embedded desktop browser (Google -> Bing US fallback)."""
        if not query or not query.strip():
            return "Error: No search query provided"

        eng = (engine or "google").strip().lower()
        if eng not in _SEARCH_ENGINES:
            return f"Error: Unsupported search engine {engine!r}; expected one of {', '.join(_SEARCH_ENGINES)}"

        from gateway.browser_bridge import BrowserUnavailableError

        encoded = quote(query.strip())
        chain = ("google", "bing") if eng == "google" else (eng,)
        last_snap: Any = None
        last_results: List[Dict[str, Any]] = []
        last_tab: Optional[str] = tab_id
        fallback_notes: List[str] = []

        for cur_eng in chain:
            try:
                snap, parsed, fail_reason, is_human_check, resolved_tab = await self._search_single_engine(
                    cur_eng, encoded, tab_id=tab_id
                )
            except asyncio.CancelledError:
                raise
            except BrowserUnavailableError as e:
                logger.warning(f"[BrowserSearch] unavailable: {e}")
                return f"Error: Browser search failed: {e}"
            except Exception as e:
                logger.warning(f"[BrowserSearch] {cur_eng} failed: {e}")
                fallback_notes.append(f"{cur_eng}: {e}")
                continue

            last_snap, last_results, last_tab = snap, parsed, resolved_tab
            if is_human_check:
                return (
                    f"[Search Engine: {cur_eng} — human verification required]\n"
                    f"{_format_snapshot(snap, search_results=parsed, tab_id=resolved_tab)}"
                )

            if not fail_reason:
                header = f"[Search Engine: {cur_eng}]"
                if fallback_notes:
                    header = f"[Search Engine: {cur_eng} (fallback after {'; '.join(fallback_notes)})]"
                return f"{header}\n{_format_snapshot(snap, search_results=parsed, tab_id=resolved_tab)}"

            logger.info(f"[BrowserSearch] {cur_eng} unusable ({fail_reason}); trying next engine")
            fallback_notes.append(f"{cur_eng}: {fail_reason}")

        if last_snap is not None:
            note = f"[Search Engine fallback exhausted: {'; '.join(fallback_notes)}]\n" if fallback_notes else ""
            return f"{note}{_format_snapshot(last_snap, search_results=last_results, tab_id=last_tab)}"
        return f"Error: Browser search failed: {'; '.join(fallback_notes) or 'all engines failed'}"

    async def _tool_browser_navigate(
        self, url: str, wait_ms: int = 800, tab_id: Optional[str] = None
    ) -> str:
        """Navigate the embedded desktop browser to a URL and return a page snapshot."""
        if not url or not url.strip():
            return "Error: No URL provided"
        raw = url.strip()
        if not raw.startswith(("http://", "https://")):
            return "Error: URL must start with http:// or https://"
        try:
            params: Dict[str, Any] = {"url": raw, "wait_ms": max(0, min(int(wait_ms), 5000))}
            if tab_id:
                params["tab_id"] = tab_id
            nav_info = await _call_bridge("navigate", params)
            resolved_tab = (nav_info.get("tabId") if isinstance(nav_info, dict) else None) or tab_id
            snap = await self._browser_snapshot_data(tab_id=resolved_tab)
            return _format_snapshot(snap, tab_id=resolved_tab)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserNavigate] failed: {e}")
            return f"Error: Browser navigation failed: {e}"

    async def _tool_browser_snapshot(
        self,
        offset: int = 0,
        limit: int = _SNAPSHOT_DEFAULT_LIMIT,
        text_offset: int = 0,
        max_text: int = _SNAPSHOT_DEFAULT_TEXT,
        tab_id: Optional[str] = None,
    ) -> str:
        """Read current page URL, title, interactive element refs, and visible text."""
        try:
            snap = await self._browser_snapshot_data(
                tab_id=tab_id,
                offset=offset,
                limit=limit,
                text_offset=text_offset,
                max_text=max_text,
            )
            return _format_snapshot(snap, tab_id=tab_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserSnapshot] failed: {e}")
            return f"Error: Browser snapshot failed: {e}"

    async def _tool_browser_screenshot(
        self, context: Any = None, tab_id: Optional[str] = None
    ) -> str:
        """Capture a PNG screenshot of the embedded browser and attach it for vision models."""
        try:
            params: Dict[str, Any] = {}
            if tab_id:
                params["tab_id"] = tab_id
            shot = await _call_bridge("screenshot", params)
            if not isinstance(shot, dict) or not shot.get("base64"):
                return "Error: Screenshot returned empty image data"

            mime = str(shot.get("mime") or "image/png")
            b64 = str(shot["base64"])
            url = str(shot.get("url") or "")
            title = str(shot.get("title") or "")
            tid = str(shot.get("tabId") or tab_id or "")
            byte_len = int(shot.get("byteLen") or len(b64) * 3 // 4)
            img_w = int(shot.get("width") or 0)
            img_h = int(shot.get("height") or 0)

            vp_line = ""
            try:
                vp = await self._eval_in_tab(
                    "({ w: window.innerWidth || 0, h: window.innerHeight || 0, dpr: window.devicePixelRatio || 1 })",
                    tab_id=tid or tab_id,
                )
                if isinstance(vp, dict) and vp.get("w"):
                    vp_line = (
                        f"Viewport (CSS px): {vp['w']}x{vp['h']} (DPR: {vp.get('dpr', 1)})\n"
                    )
            except Exception:
                vp_line = ""

            if context is not None and hasattr(context, "pending_images"):
                context.pending_images.append({
                    "mime": mime,
                    "base64": b64,
                    "url": url,
                    "title": title,
                    "tab_id": tid,
                })

            err_section = ""
            logs_data = await self._fetch_tab_logs(
                tab_id=tid or tab_id,
                only_new=True,
                include_warnings=False,
                limit=15,
            )
            if isinstance(logs_data, dict) and logs_data.get("entries"):
                err_section = "\n\n" + _format_runtime_logs(
                    logs_data,
                    heading_prefix="Runtime Errors",
                    only_new_label=True,
                )

            kb = max(1, round(byte_len / 1024))
            dims = f", {img_w}x{img_h}px" if img_w and img_h else ""
            return (
                f"Screenshot captured ({kb} KB, {mime}{dims}).\n"
                f"Tab: {tid or 'active'}\n"
                f"{vp_line}"
                f"Title: {title}\n"
                f"URL: {url}\n"
                f"Image has been attached to the conversation for visual inspection."
                f"{err_section}"
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserScreenshot] failed: {e}")
            return f"Error: Browser screenshot failed: {e}"

    async def _dispatch_mouse_click(
        self,
        cx: float,
        cy: float,
        button: str = "left",
        double_click: bool = False,
        tab_id: Optional[str] = None,
    ) -> None:
        await self._cdp_in_tab(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": cx, "y": cy},
            tab_id=tab_id,
        )
        rounds = 2 if double_click else 1
        for click_count in range(1, rounds + 1):
            await self._cdp_in_tab(
                "Input.dispatchMouseEvent",
                {
                    "type": "mousePressed",
                    "x": cx,
                    "y": cy,
                    "button": button,
                    "clickCount": click_count,
                },
                tab_id=tab_id,
            )
            await self._cdp_in_tab(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseReleased",
                    "x": cx,
                    "y": cy,
                    "button": button,
                    "clickCount": click_count,
                },
                tab_id=tab_id,
            )

    async def _tool_browser_click(
        self,
        ref: Optional[int] = None,
        selector: str = "",
        x: Optional[float] = None,
        y: Optional[float] = None,
        coordinate_space: str = "css",
        button: str = "left",
        double_click: bool = False,
        tab_id: Optional[str] = None,
    ) -> str:
        """Click an element by ref/selector or click directly at viewport coordinates (x, y)."""
        btn = (button or "left").strip().lower()
        if btn not in ("left", "right", "middle"):
            return f"Error: Invalid button {button!r}; expected left, right, or middle"

        use_cdp = (x is not None or y is not None) or btn != "left" or bool(double_click)
        try:
            if use_cdp:
                cx, cy = await self._resolve_css_point(
                    ref=ref,
                    selector=selector,
                    x=x,
                    y=y,
                    coordinate_space=coordinate_space,
                    tab_id=tab_id,
                )
                await self._dispatch_mouse_click(
                    cx, cy, button=btn, double_click=bool(double_click), tab_id=tab_id
                )
            else:
                target_sel = _resolve_target_selector(ref, selector)
                if not target_sel:
                    return "Error: Provide 'ref', 'selector', or both 'x' and 'y'"
                script = f"""(() => {{
  const el = document.querySelector({json.dumps(target_sel)});
  if (!el) return {{ ok: false, error: 'Element not found: ' + {json.dumps(target_sel)} }};
  el.scrollIntoView({{ block: 'center', inline: 'nearest' }});
  if (typeof el.focus === 'function') el.focus();
  el.dispatchEvent(new MouseEvent('mousedown', {{ bubbles: true, cancelable: true }}));
  el.dispatchEvent(new MouseEvent('mouseup', {{ bubbles: true, cancelable: true }}));
  el.click();
  return {{ ok: true, tag: el.tagName.toLowerCase(), text: (el.innerText || '').trim().slice(0, 80) }};
}})()"""
                res = await self._eval_in_tab(script, tab_id=tab_id)
                if isinstance(res, dict) and not res.get("ok"):
                    return f"Error: {res.get('error', 'Click failed')}"

            await asyncio.sleep(0.8)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            return _format_snapshot(snap, tab_id=tab_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserClick] failed: {e}")
            return f"Error: Browser click failed: {e}"

    async def _tool_browser_hover(
        self,
        ref: Optional[int] = None,
        selector: str = "",
        x: Optional[float] = None,
        y: Optional[float] = None,
        coordinate_space: str = "css",
        tab_id: Optional[str] = None,
    ) -> str:
        """Move the mouse pointer over an element or coordinate to trigger hover menus/tooltips."""
        try:
            cx, cy = await self._resolve_css_point(
                ref=ref,
                selector=selector,
                x=x,
                y=y,
                coordinate_space=coordinate_space,
                tab_id=tab_id,
            )
            await self._cdp_in_tab(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": cx, "y": cy},
                tab_id=tab_id,
            )
            await asyncio.sleep(0.35)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            return f"[Hovered at ({round(cx, 1)}, {round(cy, 1)})]\n{_format_snapshot(snap, tab_id=tab_id)}"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserHover] failed: {e}")
            return f"Error: Browser hover failed: {e}"

    async def _tool_browser_press_key(
        self,
        key: str,
        ref: Optional[int] = None,
        selector: str = "",
        tab_id: Optional[str] = None,
    ) -> str:
        """Press a keyboard key or shortcut (e.g. Escape, Tab, Enter, ArrowDown, PageDown, Ctrl+A)."""
        try:
            key_params = _parse_key_spec(key)
            target_sel = _resolve_target_selector(ref, selector)
            if target_sel:
                focus_js = f"""(() => {{
  const el = document.querySelector({json.dumps(target_sel)});
  if (!el) return {{ ok: false, error: 'Element not found: ' + {json.dumps(target_sel)} }};
  el.scrollIntoView({{ block: 'center', inline: 'nearest' }});
  if (typeof el.focus === 'function') el.focus();
  return {{ ok: true }};
}})()"""
                res = await self._eval_in_tab(focus_js, tab_id=tab_id)
                if isinstance(res, dict) and not res.get("ok"):
                    return f"Error: {res.get('error', 'Focus failed')}"

            await self._cdp_in_tab(
                "Input.dispatchKeyEvent",
                {"type": "keyDown", **key_params},
                tab_id=tab_id,
            )
            up_params = {k: v for k, v in key_params.items() if k not in ("text", "unmodifiedText", "commands")}
            await self._cdp_in_tab(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", **up_params},
                tab_id=tab_id,
            )
            await asyncio.sleep(0.35)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            return f"[Pressed {key.strip()}]\n{_format_snapshot(snap, tab_id=tab_id)}"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserPressKey] failed: {e}")
            return f"Error: Browser press_key failed: {e}"

    async def _tool_browser_type(
        self,
        text: str,
        ref: Optional[int] = None,
        selector: str = "",
        submit: bool = False,
        clear: bool = True,
        tab_id: Optional[str] = None,
    ) -> str:
        """Type text into an input element by ref number or CSS selector."""
        if ref is None and not (selector or "").strip():
            return "Error: Provide either 'ref' or 'selector'"

        target_sel = f'[data-pebble-ref="{int(ref)}"]' if ref is not None else selector.strip()
        script = f"""(() => {{
  const el = document.querySelector({json.dumps(target_sel)});
  if (!el) return {{ ok: false, error: 'Element not found: ' + {json.dumps(target_sel)} }};
  el.scrollIntoView({{ block: 'center', inline: 'nearest' }});
  el.focus();
  const nextVal = {json.dumps(bool(clear))} ? {json.dumps(str(text))} : (String(el.value || '') + {json.dumps(str(text))});
  if (el.isContentEditable) {{
    el.innerText = nextVal;
    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  }} else {{
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if (desc && desc.set) desc.set.call(el, nextVal);
    else el.value = nextVal;
    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
  }}
  if ({json.dumps(bool(submit))}) {{
    const evInit = {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true }};
    el.dispatchEvent(new KeyboardEvent('keydown', evInit));
    el.dispatchEvent(new KeyboardEvent('keypress', evInit));
    el.dispatchEvent(new KeyboardEvent('keyup', evInit));
    if (el.form) {{
      if (typeof el.form.requestSubmit === 'function') el.form.requestSubmit();
      else el.form.submit();
    }}
  }}
  return {{ ok: true }};
}})()"""
        try:
            params: Dict[str, Any] = {"script": script}
            if tab_id:
                params["tab_id"] = tab_id
            res = await _call_bridge("eval", params)
            if isinstance(res, dict) and not res.get("ok"):
                return f"Error: {res.get('error', 'Type failed')}"
            await asyncio.sleep(0.9 if submit else 0.3)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            return _format_snapshot(snap, tab_id=tab_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserType] failed: {e}")
            return f"Error: Browser type failed: {e}"

    async def _tool_browser_select(
        self,
        ref: Optional[int] = None,
        selector: str = "",
        value: Optional[str] = None,
        label: Optional[str] = None,
        index: Optional[int] = None,
        tab_id: Optional[str] = None,
    ) -> str:
        """Select an option in a <select> dropdown element by value, label text, or index."""
        target_sel = _resolve_target_selector(ref, selector)
        if not target_sel:
            return "Error: Provide either 'ref' or 'selector'"
        if value is None and label is None and index is None:
            return "Error: Provide one of 'value', 'label', or 'index'"

        script = f"""(() => {{
  const el = document.querySelector({json.dumps(target_sel)});
  if (!el) return {{ ok: false, error: 'Element not found: ' + {json.dumps(target_sel)} }};
  if (el.tagName !== 'SELECT') return {{ ok: false, error: 'Element is <' + el.tagName.toLowerCase() + '>, expected <select>' }};
  el.scrollIntoView({{ block: 'center', inline: 'nearest' }});
  el.focus();
  const opts = Array.from(el.options || []);
  let matchedIdx = -1;
  const wantValue = {json.dumps(value)};
  const wantLabel = {json.dumps(label)};
  const wantIndex = {json.dumps(index)};
  if (wantValue !== null) {{
    matchedIdx = opts.findIndex(o => o.value === String(wantValue));
  }} else if (wantLabel !== null) {{
    const target = String(wantLabel).trim();
    matchedIdx = opts.findIndex(o => String(o.text || o.label || '').trim() === target);
    if (matchedIdx < 0) {{
      const low = target.toLowerCase();
      matchedIdx = opts.findIndex(o => String(o.text || o.label || '').trim().toLowerCase() === low);
    }}
  }} else if (wantIndex !== null) {{
    const idx = parseInt(wantIndex, 10);
    if (!Number.isNaN(idx) && idx >= 0 && idx < opts.length) matchedIdx = idx;
  }}
  if (matchedIdx < 0 || !opts[matchedIdx]) {{
    const avail = opts.slice(0, 10).map((o, i) => i + ':' + o.value + '(' + (o.text || '').trim() + ')').join(', ');
    return {{ ok: false, error: 'Matching <option> not found. Available: ' + avail }};
  }}
  const chosen = opts[matchedIdx];
  const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  if (desc && desc.set) desc.set.call(el, chosen.value);
  else el.value = chosen.value;
  el.selectedIndex = matchedIdx;
  chosen.selected = true;
  el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  el.dispatchEvent(new Event('change', {{ bubbles: true }}));
  return {{
    ok: true,
    value: chosen.value,
    text: String(chosen.text || '').trim(),
    index: matchedIdx,
  }};
}})()"""
        try:
            res = await self._eval_in_tab(script, tab_id=tab_id)
            if isinstance(res, dict) and not res.get("ok"):
                return f"Error: {res.get('error', 'Select failed')}"
            await asyncio.sleep(0.4)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            chosen_desc = (
                f"[Selected option {res.get('value')!r} ({res.get('text', '')})]\n"
                if isinstance(res, dict)
                else ""
            )
            return f"{chosen_desc}{_format_snapshot(snap, tab_id=tab_id)}"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserSelect] failed: {e}")
            return f"Error: Browser select failed: {e}"

    async def _tool_browser_scroll(
        self,
        direction: str = "down",
        amount: int = 600,
        ref: Optional[int] = None,
        selector: str = "",
        tab_id: Optional[str] = None,
    ) -> str:
        """Scroll the page or a specific scrollable container and return an updated snapshot."""
        dir_norm = (direction or "down").strip().lower()
        if dir_norm not in ("up", "down", "top", "bottom", "left", "right"):
            return f"Error: Invalid direction {direction!r}; expected up, down, top, bottom, left, or right"

        amt = max(100, min(int(amount or 600), 4000))
        target_sel = _resolve_target_selector(ref, selector)

        js = f"""(() => {{
  const dir = {json.dumps(dir_norm)};
  const amt = {amt};
  const sel = {json.dumps(target_sel)};
  const isHoriz = (dir === 'left' || dir === 'right');
  const canScroll = (el) => {{
    if (!el || el === document || el === window) return false;
    return isHoriz
      ? (el.scrollWidth > el.clientWidth + 2)
      : (el.scrollHeight > el.clientHeight + 2);
  }};
  let target = null;
  if (sel) {{
    const el = document.querySelector(sel);
    if (!el) return {{ ok: false, error: 'Scroll target not found: ' + sel }};
    let cur = el;
    while (cur && cur !== document.body && cur !== document.documentElement) {{
      if (canScroll(cur)) {{ target = cur; break; }}
      cur = cur.parentElement;
    }}
    if (!target) target = el;
  }}
  if (target) {{
    if (dir === 'top') target.scrollTo({{ top: 0, behavior: 'instant' }});
    else if (dir === 'bottom') target.scrollTo({{ top: target.scrollHeight, behavior: 'instant' }});
    else if (dir === 'up') target.scrollBy({{ top: -amt, behavior: 'instant' }});
    else if (dir === 'down') target.scrollBy({{ top: amt, behavior: 'instant' }});
    else if (dir === 'left') target.scrollBy({{ left: -amt, behavior: 'instant' }});
    else if (dir === 'right') target.scrollBy({{ left: amt, behavior: 'instant' }});
    return {{
      ok: true,
      container: target.tagName.toLowerCase(),
      scrollTop: Math.round(target.scrollTop),
      scrollHeight: Math.round(target.scrollHeight),
      clientHeight: Math.round(target.clientHeight),
    }};
  }}
  if (dir === 'top') window.scrollTo({{ top: 0, behavior: 'instant' }});
  else if (dir === 'bottom') window.scrollTo({{ top: document.body.scrollHeight, behavior: 'instant' }});
  else if (dir === 'up') window.scrollBy({{ top: -amt, behavior: 'instant' }});
  else if (dir === 'down') window.scrollBy({{ top: amt, behavior: 'instant' }});
  else if (dir === 'left') window.scrollBy({{ left: -amt, behavior: 'instant' }});
  else if (dir === 'right') window.scrollBy({{ left: amt, behavior: 'instant' }});
  return {{
    ok: true,
    container: 'window',
    scrollTop: Math.round(window.scrollY || 0),
    scrollHeight: Math.round((document.documentElement || document.body).scrollHeight || 0),
    clientHeight: Math.round(window.innerHeight || 0),
  }};
}})()"""
        try:
            res = await self._eval_in_tab(js, tab_id=tab_id)
            if isinstance(res, dict) and not res.get("ok"):
                return f"Error: {res.get('error', 'Scroll failed')}"
            await asyncio.sleep(0.25)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            pos_note = ""
            if isinstance(res, dict) and res.get("container") and res.get("container") != "window":
                pos_note = (
                    f"[Scrolled <{res['container']}>: {res.get('scrollTop', 0)}+"
                    f"{res.get('clientHeight', 0)}/{res.get('scrollHeight', 0)}px]\n"
                )
            return f"{pos_note}{_format_snapshot(snap, tab_id=tab_id)}"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserScroll] failed: {e}")
            return f"Error: Browser scroll failed: {e}"

    async def _tool_browser_wait(
        self,
        selector: str = "",
        text: str = "",
        gone: bool = False,
        timeout_ms: int = 10000,
        tab_id: Optional[str] = None,
    ) -> str:
        """Wait for a selector/text to appear (or disappear with gone=True), or wait timeout_ms."""
        sel = (selector or "").strip()
        txt = text or ""
        tmo = max(100, min(int(timeout_ms or 10000), 30000))

        try:
            if not sel and not txt:
                await asyncio.sleep(tmo / 1000.0)
                snap = await self._browser_snapshot_data(tab_id=tab_id)
                return f"[Waited {tmo}ms]\n{_format_snapshot(snap, tab_id=tab_id)}"

            check_js = f"""(() => {{
  const sel = {json.dumps(sel)};
  const txt = {json.dumps(txt)};
  const wantGone = {json.dumps(bool(gone))};
  const selPresent = !sel ? null : Array.from(document.querySelectorAll(sel)).some(el => {{
    const s = window.getComputedStyle(el);
    if (!s || s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }});
  const body = (document.body && document.body.innerText) || '';
  const txtPresent = !txt ? null : body.includes(txt);
  const ok = wantGone
    ? ((selPresent === null || !selPresent) && (txtPresent === null || !txtPresent))
    : ((selPresent === null || selPresent) && (txtPresent === null || txtPresent));
  return {{ ok, selPresent, txtPresent }};
}})()"""
            start = time.monotonic()
            deadline = start + (tmo / 1000.0)
            while True:
                res = await self._eval_in_tab(check_js, tab_id=tab_id)
                if isinstance(res, dict) and res.get("ok"):
                    elapsed_ms = max(1, int((time.monotonic() - start) * 1000))
                    snap = await self._browser_snapshot_data(tab_id=tab_id)
                    return f"[Wait satisfied in {elapsed_ms}ms]\n{_format_snapshot(snap, tab_id=tab_id)}"
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(0.25, remaining))

            snap = await self._browser_snapshot_data(tab_id=tab_id)
            target_desc = " / ".join(p for p in (f"selector={sel!r}" if sel else "", f"text={txt!r}" if txt else "") if p)
            state_verb = "disappear" if gone else "appear"
            return (
                f"Error: Timed out after {tmo}ms waiting for {target_desc} to {state_verb}.\n\n"
                f"{_format_snapshot(snap, tab_id=tab_id)}"
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserWait] failed: {e}")
            return f"Error: Browser wait failed: {e}"

    async def _tool_browser_back(self, tab_id: Optional[str] = None) -> str:
        """Go back one page in the embedded browser history."""
        try:
            params: Dict[str, Any] = {}
            if tab_id:
                params["tab_id"] = tab_id
            await _call_bridge("back", params)
            await asyncio.sleep(0.4)
            snap = await self._browser_snapshot_data(tab_id=tab_id)
            return _format_snapshot(snap, tab_id=tab_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserBack] failed: {e}")
            return f"Error: Browser back failed: {e}"

    async def _tool_browser_tabs(self) -> str:
        """List all open tabs in the embedded desktop browser."""
        try:
            info = await _call_bridge("list_tabs", {})
            return _format_tabs(info)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserTabs] failed: {e}")
            return f"Error: Failed to list browser tabs: {e}"

    async def _tool_browser_new_tab(self, url: str = "", activate: bool = True) -> str:
        """Open a new tab in the embedded desktop browser."""
        raw = (url or "").strip()
        if raw and not raw.startswith(("http://", "https://")):
            return "Error: URL must start with http:// or https://"
        try:
            info = await _call_bridge("new_tab", {"url": raw, "activate": bool(activate)})
            tabs_text = _format_tabs(info)
            if raw and isinstance(info, dict):
                new_tid = info.get("tabId") or info.get("activeTabId")
                snap = await self._browser_snapshot_data(tab_id=new_tid)
                return f"{tabs_text}\n\n{_format_snapshot(snap, tab_id=new_tid)}"
            return tabs_text
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserNewTab] failed: {e}")
            return f"Error: Failed to open new tab: {e}"

    async def _tool_browser_switch_tab(self, tab_id: str) -> str:
        """Switch active tab in the embedded desktop browser and return its snapshot."""
        tid = (tab_id or "").strip()
        if not tid:
            return "Error: tab_id is required"
        try:
            info = await _call_bridge("switch_tab", {"tab_id": tid})
            snap = await self._browser_snapshot_data(tab_id=tid)
            return f"{_format_tabs(info)}\n\n{_format_snapshot(snap, tab_id=tid)}"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserSwitchTab] failed: {e}")
            return f"Error: Failed to switch tab: {e}"

    async def _tool_browser_close_tab(self, tab_id: str) -> str:
        """Close a tab in the embedded desktop browser."""
        tid = (tab_id or "").strip()
        if not tid:
            return "Error: tab_id is required"
        try:
            info = await _call_bridge("close_tab", {"tab_id": tid})
            return _format_tabs(info)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserCloseTab] failed: {e}")
            return f"Error: Failed to close tab: {e}"

    async def _tool_browser_logs(
        self,
        only_new: bool = False,
        include_warnings: bool = True,
        clear: bool = False,
        limit: int = 60,
        tab_id: Optional[str] = None,
    ) -> str:
        """Inspect buffered console errors/warnings, uncaught exceptions, and failed 4xx/5xx network requests."""
        try:
            params: Dict[str, Any] = {
                "only_new": bool(only_new),
                "include_warnings": bool(include_warnings),
                "clear": bool(clear),
                "limit": max(1, min(int(limit), 150)),
            }
            if tab_id:
                params["tab_id"] = tab_id
            data = await _call_bridge("get_logs", params)
            if not isinstance(data, dict):
                return f"## Browser Runtime Logs\n{data}"

            tid = str(data.get("tabId") or tab_id or "active")
            url = str(data.get("url") or "")
            total_buf = int(data.get("totalBuffered") or data.get("total_buffered") or 0)
            entries = data.get("entries") or []
            err_cnt = int(data.get("errorCount") or data.get("error_count") or 0)
            warn_cnt = int(data.get("warningCount") or data.get("warning_count") or 0)
            net_cnt = int(data.get("networkErrorCount") or data.get("network_error_count") or 0)

            header = [f"## Browser Runtime Logs (tab: {tid})"]
            if url:
                header.append(f"URL: {url}")
            header.append(
                f"Returned: {len(entries)} (errors: {err_cnt}, network_errors: {net_cnt}, warnings: {warn_cnt}; buffered: {total_buf})"
            )
            if not entries:
                header.append("\nNo matching console errors, uncaught exceptions, or failed network requests recorded.")
                return "\n".join(header)

            body = _format_runtime_logs(data, heading_prefix="Entries", only_new_label=bool(only_new))
            return "\n".join(header) + "\n\n" + body
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"[BrowserLogs] failed: {e}")
            return f"Error: Failed to read browser logs: {e}"

    async def _tool_browser(
        self,
        action: str = "",
        params: Any = None,
        raw_args: Optional[Dict[str, Any]] = None,
        context: Any = None,
    ) -> str:
        """Unified entry point dispatching all embedded desktop browser actions."""
        act = (action or "").strip().lower()
        if act not in _BROWSER_ACTION_SPECS:
            return (
                f"Error: Unknown browser action {action!r}. "
                f"Valid actions: {', '.join(_BROWSER_ACTION_SPECS)}.\n"
                f"Tip: call {{\"action\": \"help\"}} for parameter details."
            )

        try:
            clean_params = _normalize_browser_params(act, params, raw_args)
        except Exception as e:
            return f"Error: {e}"

        if act == "help":
            return _format_browser_help(str(clean_params.get("topic") or ""))

        spec = _BROWSER_ACTION_SPECS[act]
        method = getattr(self, spec["handler"])
        if spec.get("uses_context"):
            out = await method(context=context, **clean_params)
        else:
            out = await method(**clean_params)

        if isinstance(out, str) and out.startswith("Error:"):
            if "Example:" not in out and ("Provide " in out or "Invalid " in out or "is required" in out):
                return f"{out}\n{_format_browser_help(act)}"
        return out


READONLY_BROWSER_ACTIONS = frozenset({
    "help",
    "search",
    "navigate",
    "snapshot",
    "screenshot",
    "logs",
    "scroll",
    "wait",
    "back",
    "tabs",
})

# Declarative spec for the unified `browser(action, params)` dispatcher:
# maps action -> handler method name, allowed params, required params, signature, example, summary.
_BROWSER_ACTION_SPECS: Dict[str, Dict[str, Any]] = {
    "help": {
        "handler": None,
        "params": {"topic"},
        "signature": "topic?: string (specific action name)",
        "example": '{"action": "help", "params": {"topic": "click"}}',
        "summary": "Show full parameter docs and examples for all browser actions or a single topic.",
    },
    "search": {
        "handler": "_tool_browser_search",
        "params": {"query", "engine", "tab_id"},
        "required": ("query",),
        "signature": "query: str, engine?: 'google'|'bing'|'duckduckgo', tab_id?: str",
        "example": '{"action": "search", "params": {"query": "python asyncio", "engine": "google"}}',
        "summary": "Search the web (Google default -> stop on CAPTCHA -> Bing US fallback on load errors).",
    },
    "navigate": {
        "handler": "_tool_browser_navigate",
        "params": {"url", "wait_ms", "tab_id"},
        "required": ("url",),
        "signature": "url: str (http/https), wait_ms?: int=800, tab_id?: str",
        "example": '{"action": "navigate", "params": {"url": "https://docs.python.org/3/"}}',
        "summary": "Open an http/https URL and return interactive refs + visible text snapshot.",
    },
    "snapshot": {
        "handler": "_tool_browser_snapshot",
        "params": {"offset", "limit", "text_offset", "max_text", "tab_id"},
        "signature": "offset?: int=0, limit?: int=120, text_offset?: int=0, max_text?: int=12000, tab_id?: str",
        "example": '{"action": "snapshot", "params": {"offset": 120, "limit": 120}}',
        "summary": "Read current URL, title, [ref] interactive elements (including <select> options), and visible text.",
    },
    "screenshot": {
        "handler": "_tool_browser_screenshot",
        "params": {"tab_id"},
        "uses_context": True,
        "signature": "tab_id?: str",
        "example": '{"action": "screenshot", "params": {}}',
        "summary": "Capture a PNG screenshot and attach it for vision inspection (with CSS viewport size & DPR).",
    },
    "logs": {
        "handler": "_tool_browser_logs",
        "params": {"only_new", "include_warnings", "clear", "limit", "tab_id"},
        "signature": "only_new?: bool=false, include_warnings?: bool=true, clear?: bool=false, limit?: int=60, tab_id?: str",
        "example": '{"action": "logs", "params": {"only_new": false, "include_warnings": true}}',
        "summary": "Read buffered browser console errors/warnings, uncaught JS exceptions, and failed 4xx/5xx network requests.",
    },
    "click": {
        "handler": "_tool_browser_click",
        "params": {"ref", "selector", "x", "y", "coordinate_space", "button", "double_click", "tab_id"},
        "signature": "ref?: int | selector?: str | (x: float, y: float, coordinate_space?: 'css'|'image'), button?: 'left'|'right'|'middle', double_click?: bool, tab_id?: str",
        "example": '{"action": "click", "params": {"ref": 1}}',
        "summary": "Click an element by ref/selector or click viewport coordinates (canvas, icons, maps).",
    },
    "hover": {
        "handler": "_tool_browser_hover",
        "params": {"ref", "selector", "x", "y", "coordinate_space", "tab_id"},
        "signature": "ref?: int | selector?: str | (x: float, y: float, coordinate_space?: 'css'|'image'), tab_id?: str",
        "example": '{"action": "hover", "params": {"ref": 3}}',
        "summary": "Move pointer over element or coordinates to trigger :hover menus or tooltips.",
    },
    "press_key": {
        "handler": "_tool_browser_press_key",
        "params": {"key", "ref", "selector", "tab_id"},
        "required": ("key",),
        "signature": "key: str (e.g. 'Escape', 'Tab', 'Enter', 'ArrowDown', 'PageDown', 'Ctrl+A'), ref?: int, selector?: str, tab_id?: str",
        "example": '{"action": "press_key", "params": {"key": "Escape"}}',
        "summary": "Dispatch a real keyboard key or shortcut combination, optionally focusing ref/selector first.",
    },
    "select": {
        "handler": "_tool_browser_select",
        "params": {"ref", "selector", "value", "label", "index", "tab_id"},
        "signature": "(ref?: int | selector?: str), (value?: str | label?: str | index?: int), tab_id?: str",
        "example": '{"action": "select", "params": {"ref": 2, "label": "China"}}',
        "summary": "Select an <option> inside a native <select> element and emit input/change events.",
    },
    "type": {
        "handler": "_tool_browser_type",
        "params": {"text", "ref", "selector", "submit", "clear", "tab_id"},
        "required": ("text",),
        "signature": "text: str, (ref?: int | selector?: str), submit?: bool=false, clear?: bool=true, tab_id?: str",
        "example": '{"action": "type", "params": {"ref": 1, "text": "asyncio", "submit": true}}',
        "summary": "Fill an input, textarea, or contenteditable field (supports React/Vue controlled inputs).",
    },
    "scroll": {
        "handler": "_tool_browser_scroll",
        "params": {"direction", "amount", "ref", "selector", "tab_id"},
        "signature": "direction?: 'down'|'up'|'top'|'bottom'|'left'|'right', amount?: int=600, ref?: int, selector?: str, tab_id?: str",
        "example": '{"action": "scroll", "params": {"direction": "down", "amount": 600}}',
        "summary": "Scroll the page window or a specific inner overflow container (by ref/selector).",
    },
    "wait": {
        "handler": "_tool_browser_wait",
        "params": {"selector", "text", "gone", "timeout_ms", "tab_id"},
        "signature": "selector?: str, text?: str, gone?: bool=false, timeout_ms?: int=10000, tab_id?: str",
        "example": '{"action": "wait", "params": {"text": "Results ready", "timeout_ms": 8000}}',
        "summary": "Wait until selector/text appears (or disappears with gone=true), or sleep timeout_ms.",
    },
    "back": {
        "handler": "_tool_browser_back",
        "params": {"tab_id"},
        "signature": "tab_id?: str",
        "example": '{"action": "back", "params": {}}',
        "summary": "Navigate back one step in tab history.",
    },
    "tabs": {
        "handler": "_tool_browser_tabs",
        "params": set(),
        "signature": "(no parameters)",
        "example": '{"action": "tabs", "params": {}}',
        "summary": "List all open browser tabs with tabId, title, URL, and active marker.",
    },
    "new_tab": {
        "handler": "_tool_browser_new_tab",
        "params": {"url", "activate"},
        "signature": "url?: str, activate?: bool=true",
        "example": '{"action": "new_tab", "params": {"url": "https://example.com", "activate": true}}',
        "summary": "Open a new browser tab (sharing login cookies) and optionally switch to it.",
    },
    "switch_tab": {
        "handler": "_tool_browser_switch_tab",
        "params": {"tab_id"},
        "required": ("tab_id",),
        "signature": "tab_id: str",
        "example": '{"action": "switch_tab", "params": {"tab_id": "tab-2"}}',
        "summary": "Switch focus to an existing tab and return its snapshot.",
    },
    "close_tab": {
        "handler": "_tool_browser_close_tab",
        "params": {"tab_id"},
        "required": ("tab_id",),
        "signature": "tab_id: str",
        "example": '{"action": "close_tab", "params": {"tab_id": "tab-2"}}',
        "summary": "Close a tab by tab_id.",
    },
}


def _format_browser_help(topic: str = "") -> str:
    key = (topic or "").strip().lower()
    if key:
        spec = _BROWSER_ACTION_SPECS.get(key)
        if not spec:
            return (
                f"Error: Unknown help topic {topic!r}. "
                f"Available actions: {', '.join(_BROWSER_ACTION_SPECS)}"
            )
        return (
            f"## browser action: `{key}`\n"
            f"- Summary: {spec['summary']}\n"
            f"- Params: `{spec['signature']}`\n"
            f"- Example: `{spec['example']}`"
        )

    lines = ["## Embedded Browser (`browser`) Actions (`topic` for full example)"]
    for act, spec in _BROWSER_ACTION_SPECS.items():
        if act == "help":
            continue
        lines.append(f"- `{act}`: `{spec['signature']}`")
    return "\n".join(lines)


def _normalize_browser_params(
    act: str,
    params: Any,
    raw_args: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    spec = _BROWSER_ACTION_SPECS[act]
    allowed: set[str] = spec["params"]

    parsed: Dict[str, Any] = {}
    if isinstance(params, dict):
        parsed.update(params)
    elif isinstance(params, str) and params.strip():
        loaded = json.loads(params)
        if not isinstance(loaded, dict):
            raise ValueError("'params' JSON string must decode to an object")
        parsed.update(loaded)
    elif params is not None:
        raise ValueError("'params' must be a JSON object")

    # Resilient fallback: if caller passed action params at top level alongside action,
    # adopt allowed keys not already present in `params`.
    if isinstance(raw_args, dict):
        for k, v in raw_args.items():
            if k in ("action", "params"):
                continue
            if k not in parsed:
                parsed[k] = v

    unknown = sorted(k for k in parsed if k not in allowed)
    if unknown:
        raise ValueError(
            f"Unsupported param(s) {unknown} for action {act!r}.\n"
            f"{_format_browser_help(act)}"
        )

    for req in spec.get("required", ()):
        val = parsed.get(req)
        if val is None or (isinstance(val, str) and not val.strip()):
            raise ValueError(
                f"Missing required param {req!r} for action {act!r}.\n"
                f"{_format_browser_help(act)}"
            )

    return parsed
