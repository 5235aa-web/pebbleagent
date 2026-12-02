"""Bridge between backend agent browser tools and the Tauri desktop WebView2."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


class BrowserUnavailableError(RuntimeError):
    """Raised when no desktop embedded browser client is connected."""


class BrowserCommandError(RuntimeError):
    """Raised when the desktop embedded browser reports an execution failure."""


_lock = threading.Lock()
_desktop_ws: Any = None
_ws_loop: Optional[asyncio.AbstractEventLoop] = None
_custom_sender: Optional[Callable[[Dict[str, Any]], None]] = None
_pending: Dict[str, Dict[str, Any]] = {}


def register_client(ws: Any, loop: Optional[asyncio.AbstractEventLoop], available: bool) -> None:
    """Register or unregister a WebSocket client as the active desktop browser host."""
    global _desktop_ws, _ws_loop
    with _lock:
        if available:
            _desktop_ws = ws
            _ws_loop = loop
            logger.info("[BrowserBridge] Desktop embedded browser registered")
        elif _desktop_ws is ws:
            _desktop_ws = None
            _ws_loop = None
            logger.info("[BrowserBridge] Desktop embedded browser unregistered")


def unregister_client(ws: Any) -> None:
    """Clean up when a WebSocket connection closes."""
    global _desktop_ws, _ws_loop
    failed_waiters = []
    with _lock:
        if _desktop_ws is ws:
            _desktop_ws = None
            _ws_loop = None
            for entry in _pending.values():
                entry["ok"] = False
                entry["error"] = "Desktop browser connection closed"
                failed_waiters.append(entry["event"])
            logger.info("[BrowserBridge] Desktop browser disconnected")
    for ev in failed_waiters:
        ev.set()


def set_test_sender(sender: Optional[Callable[[Dict[str, Any]], None]]) -> None:
    """Install a synchronous test hook replacing WS dispatch (tests only)."""
    global _custom_sender
    with _lock:
        _custom_sender = sender


def has_client() -> bool:
    """True when either a desktop WebSocket host or a test hook is active."""
    with _lock:
        return _custom_sender is not None or (_desktop_ws is not None and _ws_loop is not None)


def submit_result(request_id: str, ok: bool, result: Any = None, error: str = "") -> bool:
    """Resolve a pending browser command from the frontend `browser.result` RPC."""
    if not request_id:
        return False
    with _lock:
        entry = _pending.get(request_id)
        if entry is None:
            return False
        entry["ok"] = bool(ok)
        entry["result"] = result
        entry["error"] = str(error or "")
        ev: threading.Event = entry["event"]
    ev.set()
    return True


async def call_browser(action: str, params: Optional[Dict[str, Any]] = None, timeout: float = 25.0) -> Any:
    """Send a command to the desktop embedded browser and await its reply."""
    request_id = f"br_{uuid.uuid4().hex[:12]}"
    ev = threading.Event()
    payload = {
        "request_id": request_id,
        "action": action,
        "params": params or {},
    }

    with _lock:
        sender = _custom_sender
        ws = _desktop_ws
        loop = _ws_loop
        if sender is None and (ws is None or loop is None):
            raise BrowserUnavailableError(
                "Embedded desktop browser is not connected. Open the Pebble Agent desktop window to use browser tools."
            )
        _pending[request_id] = {
            "event": ev,
            "ok": False,
            "result": None,
            "error": "",
        }

    try:
        if sender is not None:
            sender(payload)
        else:
            msg = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "event",
                    "params": {"type": "browser.command", "payload": payload},
                },
                ensure_ascii=False,
            )
            fut = asyncio.run_coroutine_threadsafe(ws.send(msg), loop)
            await asyncio.to_thread(fut.result, 5.0)

        finished = await asyncio.to_thread(ev.wait, timeout)
        if not finished:
            raise BrowserCommandError(f"Browser command '{action}' timed out after {timeout:.0f}s")

        with _lock:
            entry = _pending.get(request_id, {})
            ok = bool(entry.get("ok"))
            result = entry.get("result")
            error = str(entry.get("error") or "")

        if not ok:
            raise BrowserCommandError(error or f"Browser command '{action}' failed")
        return result
    finally:
        with _lock:
            _pending.pop(request_id, None)
