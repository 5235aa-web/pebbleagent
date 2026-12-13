"""Session-scoped background subprocess manager for long-running commands."""

from __future__ import annotations

import atexit
import asyncio
import codecs
from collections import deque
from dataclasses import dataclass, field
import logging
import os
import re
import signal
import subprocess
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple
import uuid

logger = logging.getLogger(__name__)

MAX_RUNNING_PER_SESSION = 16
MAX_FINISHED_RETAINED = 20
MAX_BUFFER_CHARS = 512_000
DEFAULT_OUTPUT_MAX_CHARS = 16_000
MAX_WAIT_MS = 30_000

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def strip_ansi(text: str) -> str:
    """Remove terminal ANSI CSI escape sequences so logs stay readable for models."""
    if not text or "\x1b" not in text:
        return text
    return _ANSI_ESCAPE_RE.sub("", text)


def terminate_process_tree_sync(process: subprocess.Popen) -> None:
    """Best-effort termination of a subprocess and all of its child processes."""
    if process is None or process.poll() is not None:
        return
    try:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5,
                )
            except Exception:
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                return
            except Exception:
                process.terminate()
            deadline = time.time() + 0.25
            while time.time() < deadline:
                if process.poll() is not None:
                    return
                time.sleep(0.03)
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except Exception:
                    process.kill()
    except ProcessLookupError:
        return
    except Exception as exc:
        logger.warning("[BgProcess] Failed to terminate process tree pid=%s: %s", getattr(process, "pid", "?"), exc)
        try:
            process.kill()
        except Exception:
            pass


async def terminate_process_tree(process: subprocess.Popen) -> None:
    """Async wrapper around process-tree termination."""
    if process is None or process.poll() is not None:
        return
    await asyncio.to_thread(terminate_process_tree_sync, process)


@dataclass
class ManagedProcess:
    """Single managed background subprocess with incremental output cursor."""

    task_id: str
    session_id: str
    command: str
    cwd: str
    process: subprocess.Popen
    pid: int
    created_at: float = field(default_factory=time.time)
    ended_at: Optional[float] = None
    exit_code: Optional[int] = None
    killed_by_user: bool = False

    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _cond: threading.Condition = field(init=False, repr=False)
    _chunks: Deque[str] = field(default_factory=deque, init=False, repr=False)
    _buf_start: int = field(default=0, init=False, repr=False)
    _total_written: int = field(default=0, init=False, repr=False)
    _read_offset: int = field(default=0, init=False, repr=False)
    _live_offset: int = field(default=0, init=False, repr=False)
    _reader_thread: Optional[threading.Thread] = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self._cond = threading.Condition(self._lock)

    def start_reader(self) -> None:
        thread = threading.Thread(
            target=self._drain_loop,
            name=f"bg-reader-{self.task_id}",
            daemon=True,
        )
        self._reader_thread = thread
        thread.start()

    def _append_chunk(self, text: str) -> None:
        if not text:
            return
        with self._cond:
            self._chunks.append(text)
            self._total_written += len(text)
            while self._total_written - self._buf_start > MAX_BUFFER_CHARS and self._chunks:
                dropped = self._chunks.popleft()
                self._buf_start += len(dropped)
            self._cond.notify_all()

    def _drain_loop(self) -> None:
        pipe = self.process.stdout
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            read_fn = getattr(pipe, "read1", pipe.read) if pipe is not None else None
            if read_fn is not None:
                while True:
                    raw = read_fn(4096)
                    if not raw:
                        break
                    text = decoder.decode(raw, final=False)
                    if text:
                        self._append_chunk(text)
                tail = decoder.decode(b"", final=True)
                if tail:
                    self._append_chunk(tail)
        except Exception:
            pass
        finally:
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass
            try:
                rc = self.process.wait(timeout=1.0)
            except Exception:
                rc = self.process.poll()
            with self._cond:
                if rc is not None and self.exit_code is None:
                    self.exit_code = rc
                    self.ended_at = self.ended_at or time.time()
                self._cond.notify_all()

    def _sync_exit_locked(self) -> None:
        if self.exit_code is None:
            rc = self.process.poll()
            if rc is not None:
                self.exit_code = rc
                self.ended_at = self.ended_at or time.time()

    def is_running(self) -> bool:
        with self._lock:
            self._sync_exit_locked()
            return self.exit_code is None

    def _slice_from_locked(self, start_offset: int) -> Tuple[str, int]:
        """Extract buffered text from `start_offset` to `_total_written`, returning `(text, dropped_chars)`."""
        dropped = 0
        effective_start = start_offset
        if effective_start < self._buf_start:
            dropped = self._buf_start - effective_start
            effective_start = self._buf_start

        if effective_start >= self._total_written:
            return "", dropped

        parts: List[str] = []
        cursor = self._buf_start
        for chunk in self._chunks:
            chunk_end = cursor + len(chunk)
            if chunk_end <= effective_start:
                cursor = chunk_end
                continue
            rel_start = max(0, effective_start - cursor)
            parts.append(chunk[rel_start:])
            cursor = chunk_end
        return "".join(parts), dropped

    def consume_live_delta(self) -> str:
        """Consume incremental chunks specifically for live UI streaming during launch."""
        with self._lock:
            text, _ = self._slice_from_locked(self._live_offset)
            self._live_offset = self._total_written
            return text

    def consume_unread(self, max_chars: int = DEFAULT_OUTPUT_MAX_CHARS) -> Tuple[str, int]:
        """Consume all unread output since the previous read cursor, keeping the latest `max_chars`."""
        cap = max(256, int(max_chars or DEFAULT_OUTPUT_MAX_CHARS))
        with self._lock:
            self._sync_exit_locked()
            raw_text, dropped = self._slice_from_locked(self._read_offset)
            self._read_offset = self._total_written

        clean = strip_ansi(raw_text)
        omitted = dropped
        if len(clean) > cap:
            omitted += len(clean) - cap
            clean = clean[-cap:]
        return clean, omitted

    def wait_activity(self, timeout_sec: float) -> bool:
        """Block up to `timeout_sec` until unread output exists or the process exits."""
        if timeout_sec <= 0:
            with self._lock:
                self._sync_exit_locked()
                return self._total_written > self._read_offset or self.exit_code is not None
        with self._cond:
            self._sync_exit_locked()
            if self._total_written > self._read_offset or self.exit_code is not None:
                return True
            self._cond.wait(timeout=timeout_sec)
            self._sync_exit_locked()
            return self._total_written > self._read_offset or self.exit_code is not None

    def write_stdin(self, text: str, append_newline: bool = True) -> int:
        """Write text to the process stdin pipe and return byte count written."""
        with self._lock:
            self._sync_exit_locked()
            if self.exit_code is not None:
                raise RuntimeError(f"Process {self.task_id} has already exited (exit_code={self.exit_code})")
            stdin = self.process.stdin
            if stdin is None or stdin.closed:
                raise RuntimeError(f"Process {self.task_id} stdin is closed")

        payload = text
        if append_newline and not payload.endswith(("\n", "\r")):
            payload += "\n"
        raw = payload.encode("utf-8")
        stdin.write(raw)
        stdin.flush()
        return len(raw)

    def join_reader(self, timeout_sec: float = 0.6) -> None:
        thread = self._reader_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout_sec)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self._sync_exit_locked()
            running = self.exit_code is None
            end_ts = self.ended_at or time.time()
            return {
                "task_id": self.task_id,
                "session_id": self.session_id,
                "pid": self.pid,
                "status": "running" if running else "exited",
                "exit_code": self.exit_code,
                "killed": self.killed_by_user,
                "elapsed_s": round(max(0.0, end_ts - self.created_at), 2),
                "unread_chars": max(0, self._total_written - self._read_offset),
                "total_chars": self._total_written,
                "cwd": self.cwd,
                "command": self.command,
            }


class BackgroundProcessManager:
    """Thread-safe registry for session-scoped background processes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: Dict[Tuple[str, str], ManagedProcess] = {}

    @staticmethod
    def normalize_session_id(session_id: Optional[str]) -> str:
        sid = (session_id or "").strip()
        return sid or "default"

    def _prune_finished_locked(self, session_id: str) -> None:
        finished = [
            (key, entry)
            for key, entry in self._tasks.items()
            if key[0] == session_id and not entry.is_running()
        ]
        if len(finished) <= MAX_FINISHED_RETAINED:
            return
        finished.sort(key=lambda item: item[1].ended_at or item[1].created_at)
        for key, _ in finished[: len(finished) - MAX_FINISHED_RETAINED]:
            self._tasks.pop(key, None)

    def spawn(
        self,
        *,
        session_id: Optional[str],
        argv: List[str],
        command_display: str,
        cwd: str,
        extra_env: Optional[Dict[str, str]] = None,
    ) -> ManagedProcess:
        sid = self.normalize_session_id(session_id)
        with self._lock:
            running_count = sum(
                1
                for key, entry in self._tasks.items()
                if key[0] == sid and entry.is_running()
            )
            if running_count >= MAX_RUNNING_PER_SESSION:
                raise RuntimeError(
                    f"Too many running background processes in this session ({running_count}/{MAX_RUNNING_PER_SESSION}). "
                    f"Kill unused tasks with bg_process(action='kill', task_id=...) first."
                )
            self._prune_finished_locked(sid)

        env = os.environ.copy()
        env.setdefault("PYTHONUNBUFFERED", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("NO_COLOR", "1")
        env.setdefault("FORCE_COLOR", "0")
        if extra_env:
            env.update(extra_env)

        popen_kwargs: Dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "cwd": cwd,
            "env": env,
        }
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
            if creationflags:
                popen_kwargs["creationflags"] = creationflags
        else:
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(argv, **popen_kwargs)
        task_id = f"bg_{uuid.uuid4().hex[:8]}"
        entry = ManagedProcess(
            task_id=task_id,
            session_id=sid,
            command=command_display,
            cwd=cwd,
            process=proc,
            pid=proc.pid,
        )
        with self._lock:
            self._tasks[(sid, task_id)] = entry
        entry.start_reader()
        return entry

    def get(self, session_id: Optional[str], task_id: str) -> Optional[ManagedProcess]:
        sid = self.normalize_session_id(session_id)
        tid = (task_id or "").strip()
        if not tid:
            return None
        with self._lock:
            return self._tasks.get((sid, tid))

    def remove(self, session_id: Optional[str], task_id: str) -> Optional[ManagedProcess]:
        sid = self.normalize_session_id(session_id)
        tid = (task_id or "").strip()
        with self._lock:
            return self._tasks.pop((sid, tid), None)

    def list_session(self, session_id: Optional[str]) -> List[Dict[str, Any]]:
        sid = self.normalize_session_id(session_id)
        with self._lock:
            entries = [entry for key, entry in self._tasks.items() if key[0] == sid]
        snapshots = [entry.snapshot() for entry in entries]
        snapshots.sort(key=lambda item: (0 if item["status"] == "running" else 1, -item["elapsed_s"]))
        return snapshots

    def kill_task_sync(self, session_id: Optional[str], task_id: str) -> Optional[ManagedProcess]:
        entry = self.get(session_id, task_id)
        if entry is None:
            return None
        entry.killed_by_user = True
        terminate_process_tree_sync(entry.process)
        entry.join_reader(0.8)
        with entry._cond:
            entry._sync_exit_locked()
            if entry.exit_code is None:
                entry.exit_code = -1
                entry.ended_at = entry.ended_at or time.time()
            entry._cond.notify_all()
        return entry

    def cleanup_session(self, session_id: Optional[str]) -> int:
        sid = self.normalize_session_id(session_id)
        with self._lock:
            keys = [key for key in self._tasks if key[0] == sid]
            entries = [self._tasks.pop(key) for key in keys]
        killed = 0
        for entry in entries:
            if entry.is_running():
                entry.killed_by_user = True
                terminate_process_tree_sync(entry.process)
                entry.join_reader(0.5)
                killed += 1
        return killed

    def shutdown_all(self) -> int:
        with self._lock:
            entries = list(self._tasks.values())
            self._tasks.clear()
        killed = 0
        for entry in entries:
            if entry.is_running():
                entry.killed_by_user = True
                terminate_process_tree_sync(entry.process)
                entry.join_reader(0.5)
                killed += 1
        return killed


_manager = BackgroundProcessManager()


def get_background_process_manager() -> BackgroundProcessManager:
    """Return the process-wide background subprocess manager singleton."""
    return _manager


def cleanup_session_processes(session_id: Optional[str]) -> int:
    """Terminate and remove all background processes owned by a session."""
    if not session_id:
        return 0
    return _manager.cleanup_session(session_id)


def shutdown_all_background_processes() -> int:
    """Terminate all active background processes on server shutdown."""
    return _manager.shutdown_all()


atexit.register(shutdown_all_background_processes)
