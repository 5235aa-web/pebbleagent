"""Runtime data-directory isolation and PEP 578 write/read guard for tests.

Guarantees that no test process (nor any subprocess it launches directly, via
`unittest`, via `pytest`, or via an IDE runner) can touch the real ``~/.pebble``
folder, while keeping packaged and production entry points untouched.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Optional

APP_DIR_NAME = ".pebble"

# Shipped entry points must never be mistaken for test runs, even if some third-party
# dependency imports `unittest` as a side effect.
_PRODUCTION_ENTRIES = frozenset({
    "run_backend.py",
    "pebble-backend.exe",
})
_PRODUCTION_MODULES = frozenset({
    "uvicorn",
    "fastapi",
    "gateway.ws_server",
})

_AUDIT_HOOK_INSTALLED = False
_AUDIT_GUARD_STATE = threading.local()


def _is_frozen() -> bool:
    """True when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def real_pebble_root() -> Path:
    """The real ``~/.pebble`` folder on this machine; never a valid test target."""
    return Path.home() / APP_DIR_NAME


def _is_under_real_pebble(candidate: Path) -> bool:
    try:
        real = real_pebble_root().resolve()
        resolved = candidate.expanduser().resolve()
        return resolved == real or resolved.is_relative_to(real)
    except OSError:
        return False


def assert_safe_pebble_path(target: Path) -> Path:
    """Fail loudly if a test process attempts to target the real ``~/.pebble``."""
    if _looks_like_test_run() and _is_under_real_pebble(target):
        raise RuntimeError(
            f"refusing test access inside the real {APP_DIR_NAME} root: {target}"
        )
    return target


def install_test_pebble_guard() -> bool:
    """Install a permanent PEP 578 audit hook blocking access into real ``~/.pebble``."""
    global _AUDIT_HOOK_INSTALLED
    if _AUDIT_HOOK_INSTALLED:
        return False
    if not _looks_like_test_run():
        return False

    real_prefix = os.path.normcase(os.path.realpath(str(real_pebble_root())))
    blocked_single_events = frozenset({
        "os.remove",
        "os.unlink",
        "os.rmdir",
        "os.mkdir",
        "os.listdir",
        "os.scandir",
        "os.chmod",
        "os.chown",
        "os.truncate",
        "os.chdir",
        "sqlite3.connect",
    })
    blocked_pair_events = frozenset({
        "os.rename",
        "os.replace",
        "os.link",
        "os.symlink",
    })

    def _hit_real_pebble(raw: object) -> Optional[str]:
        if isinstance(raw, bytes):
            text = os.fsdecode(raw)
        elif isinstance(raw, str):
            text = raw
        else:
            return None
        s = text.strip()
        if not s or s == ":memory:" or s.startswith("file::memory:"):
            return None
        if s.startswith("file:"):
            s = s[5:].split("?", 1)[0]
            if os.name == "nt" and s.startswith("/") and len(s) > 2 and s[2] == ":":
                s = s[1:]
        resolved = os.path.normcase(os.path.realpath(os.path.abspath(s)))
        if resolved == real_prefix or resolved.startswith(real_prefix + os.sep):
            return resolved
        return None

    def _audit_guard(event: str, args: tuple) -> None:
        if getattr(_AUDIT_GUARD_STATE, "active", False):
            return
        if not _looks_like_test_run():
            return

        if event == "open":
            if not args:
                return
            targets = (args[0],)
        elif event in blocked_single_events:
            targets = (args[0],) if args else ()
        elif event in blocked_pair_events:
            targets = args[:2]
        elif event == "subprocess.Popen":
            # Block child processes whose cwd is inside real ~/.pebble or whose
            # literal command line names the real ~/.pebble path.
            _AUDIT_GUARD_STATE.active = True
            try:
                cwd = args[2] if len(args) > 2 else None
                if cwd is not None:
                    hit = _hit_real_pebble(cwd)
                    if hit is not None:
                        raise PermissionError(
                            f"Blocked test subprocess cwd inside real {APP_DIR_NAME}: {hit}"
                        )
                cmd_arg = args[1] if len(args) > 1 else None
                cmd_text = (
                    " ".join(str(x) for x in cmd_arg)
                    if isinstance(cmd_arg, (list, tuple))
                    else str(cmd_arg or "")
                )
                if real_prefix in os.path.normcase(cmd_text):
                    raise PermissionError(
                        f"Blocked test subprocess referencing real {APP_DIR_NAME}: {real_prefix}"
                    )
            finally:
                _AUDIT_GUARD_STATE.active = False
            return
        elif event == "os.system":
            cmd_text = os.fsdecode(args[0]) if args and isinstance(args[0], bytes) else str(args[0] if args else "")
            if real_prefix in os.path.normcase(cmd_text):
                raise PermissionError(
                    f"Blocked test os.system referencing real {APP_DIR_NAME}: {real_prefix}"
                )
            return
        else:
            return

        _AUDIT_GUARD_STATE.active = True
        try:
            for item in targets:
                hit = _hit_real_pebble(item)
                if hit is not None:
                    raise PermissionError(
                        f"Blocked test {event} against real user {APP_DIR_NAME}: {hit}"
                    )
        finally:
            _AUDIT_GUARD_STATE.active = False

    sys.addaudithook(_audit_guard)
    _AUDIT_HOOK_INSTALLED = True
    return True


def _looks_like_test_run() -> bool:
    """True when this interpreter is executing tests."""
    if os.getenv("PEBBLE_TESTING") == "1":
        return True
    if _is_frozen():
        return False

    main = sys.modules.get("__main__")
    main_file = getattr(main, "__file__", None) or "" if main is not None else ""
    if main_file:
        try:
            resolved = Path(main_file).resolve()
            name = resolved.name.lower()
            if "unittest_runner" in name or "pytest_runner" in name:
                return True
            if name in _PRODUCTION_ENTRIES and resolved.parent.name not in ("test", "tests"):
                return False
            if resolved.parent.name in ("test", "tests") and (
                resolved.stem.startswith("test_") or resolved.name == "run_all.py"
            ):
                return True
        except OSError:
            pass

    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("PYTEST_ADDOPTS"):
        return True
    if "pytest" in sys.modules:
        return True

    argv = " ".join(str(x) for x in (getattr(sys, "argv", None) or ())).lower()
    if "unittest" in argv or "pytest" in argv:
        return True

    if main is not None:
        spec = getattr(main, "__spec__", None)
        if spec is not None:
            spec_name = str(getattr(spec, "name", "") or "").lower()
            spec_root = spec_name.split(".")[0]
            if spec_root == "unittest":
                return True
            if spec_name in _PRODUCTION_MODULES or spec_root in _PRODUCTION_MODULES:
                return False

    return "unittest" in sys.modules


def ensure_test_data_home() -> Optional[Path]:
    """Ensure test runs point PEBBLE_HOME to a throwaway tempdir and install audit guard."""
    if not _looks_like_test_run():
        return None

    for env_key in ("PEBBLE_HOME", "PEBBLE_CONFIG_DIR"):
        raw = os.getenv(env_key, "").strip()
        if raw:
            candidate = Path(raw).expanduser()
            if _is_under_real_pebble(candidate):
                raise RuntimeError(
                    f"refusing to run tests with {env_key} pointing inside real "
                    f"{real_pebble_root()}: {candidate}"
                )

    install_test_pebble_guard()

    current = os.getenv("PEBBLE_HOME", "").strip()
    if current:
        return Path(current).expanduser().resolve()

    root = Path(tempfile.mkdtemp(prefix="pebble-test-"))
    os.environ["PEBBLE_HOME"] = str(root)
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    return root


ensure_test_data_home()
