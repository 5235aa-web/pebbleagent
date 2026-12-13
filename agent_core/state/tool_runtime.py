"""Runtime coordination for live tool output streaming and per-tool user abort."""

import threading
from typing import Any, Callable, Dict, Optional

_lock = threading.Lock()
_abort_events: Dict[str, threading.Event] = {}
_output_sinks: Dict[str, Callable[[str, str], None]] = {}
_subagent_sinks: Dict[str, Callable[[Dict[str, Any]], None]] = {}
_usage_sinks: Dict[str, Callable[[Dict[str, Any]], None]] = {}


def register_tool_abort(tool_id: str) -> threading.Event:
    """Register an abort event for a running tool call."""
    with _lock:
        ev = _abort_events.get(tool_id)
        if ev is None:
            ev = threading.Event()
            _abort_events[tool_id] = ev
        return ev


def request_tool_abort(tool_id: str) -> bool:
    """Signal a running tool call to abort. Returns True if an active tool matched."""
    if not tool_id:
        return False
    with _lock:
        ev = _abort_events.get(tool_id)
        if ev is None:
            return False
        ev.set()
        return True


def is_tool_aborted(tool_id: Optional[str]) -> bool:
    """Check whether the user requested an abort for this specific tool call."""
    if not tool_id:
        return False
    with _lock:
        ev = _abort_events.get(tool_id)
        return bool(ev is not None and ev.is_set())


def clear_tool_abort(tool_id: Optional[str]) -> None:
    """Remove the abort handle once the tool finishes."""
    if not tool_id:
        return
    with _lock:
        _abort_events.pop(tool_id, None)


def register_output_sink(session_id: str, sink: Callable[[str, str], None]) -> None:
    """Register a live output callback `(tool_id, chunk)` for a running session."""
    if not session_id:
        return
    with _lock:
        _output_sinks[session_id] = sink


def unregister_output_sink(session_id: str) -> None:
    """Unregister the live output callback for a session."""
    if not session_id:
        return
    with _lock:
        _output_sinks.pop(session_id, None)


def emit_tool_output(session_id: Optional[str], tool_id: Optional[str], chunk: str) -> None:
    """Forward a live output chunk to the session sink if one is attached."""
    if not session_id or not tool_id or not chunk:
        return
    with _lock:
        sink = _output_sinks.get(session_id)
    if sink is None:
        return
    try:
        sink(tool_id, chunk)
    except Exception:
        pass


def register_subagent_sink(session_id: str, sink: Callable[[Dict[str, Any]], None]) -> None:
    """Register a live subagent event callback for a running session."""
    if not session_id:
        return
    with _lock:
        _subagent_sinks[session_id] = sink


def unregister_subagent_sink(session_id: str) -> None:
    """Unregister the live subagent event callback for a session."""
    if not session_id:
        return
    with _lock:
        _subagent_sinks.pop(session_id, None)


def emit_subagent_event(session_id: Optional[str], payload: Dict[str, Any]) -> None:
    """Forward a subagent lifecycle/step event to the session sink if attached."""
    if not session_id or not isinstance(payload, dict):
        return
    with _lock:
        sink = _subagent_sinks.get(session_id)
    if sink is None:
        return
    try:
        sink(payload)
    except Exception:
        pass


def register_usage_sink(session_id: str, sink: Callable[[Dict[str, Any]], None]) -> None:
    """Register a live usage callback for a running session."""
    if not session_id:
        return
    with _lock:
        _usage_sinks[session_id] = sink


def unregister_usage_sink(session_id: str) -> None:
    """Unregister the live usage callback for a session."""
    if not session_id:
        return
    with _lock:
        _usage_sinks.pop(session_id, None)


def emit_usage_event(session_id: Optional[str], payload: Dict[str, Any]) -> None:
    """Forward a live usage update payload (without mutating context occupancy) to the session sink."""
    if not session_id or not isinstance(payload, dict):
        return
    with _lock:
        sink = _usage_sinks.get(session_id)
    if sink is None:
        return
    try:
        sink(payload)
    except Exception:
        pass
