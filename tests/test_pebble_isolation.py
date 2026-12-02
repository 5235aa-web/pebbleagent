#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""No test may ever read, write, or touch the real ``~/.pebble`` folder.

Combines four layers of defense:
  1. Runtime path redirect (``agent_core.runtime_paths``) moves ``PEBBLE_HOME`` to
     a throwaway temp directory before any module reads it, while refusing an
     explicit override aimed at ``~/.pebble``.
  2. PEP 578 audit hook (``sys.addaudithook``) blocks file opens, directory
     listings, mkdir/rmdir/unlink/rename/replace/chdir, sqlite3 connections,
     and child-process invocations targeting real ``~/.pebble``.
  3. AST static audit across every ``tests/*.py`` ensuring no test hardcodes
     ``.pebble``, inspects user home/env directories, reloads ``runtime_paths``,
     or spawns subprocesses without preserving ``PEBBLE_HOME``.
  4. Production entry checks ensuring ``run_backend.py`` / ``pebble-backend.exe``
     and server modules keep their configured data root.

Run: python tests/test_pebble_isolation.py   (exit 0 = pass)
"""
import ast
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = TEST_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent_core import runtime_paths

REAL_ROOT = Path.home() / ".pebble"
_HOME_ENV_KEYS = frozenset({"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"})


def _probe_source() -> str:
    return (
        "import os, sys\n"
        f"sys.path.insert(0, r\"{PROJECT_ROOT}\")\n"
        "from agent_core import runtime_paths\n"
        "print(os.environ.get('PEBBLE_HOME', ''))\n"
    )


class DataRootIsolationTest(unittest.TestCase):
    def test_guard_recognises_this_process_as_test_run(self):
        self.assertTrue(runtime_paths._looks_like_test_run())

    def test_pebble_home_is_not_real_install(self):
        cur = Path(os.environ.get("PEBBLE_HOME", "")).resolve()
        self.assertNotEqual(cur, REAL_ROOT.resolve())
        self.assertFalse(cur.is_relative_to(REAL_ROOT.resolve()))

    def test_pebble_home_lives_under_temp_dir(self):
        temp = Path(tempfile.gettempdir()).resolve()
        cur = Path(os.environ["PEBBLE_HOME"]).resolve()
        self.assertTrue(
            cur.is_relative_to(temp),
            f"{cur} is not under system tempdir {temp}",
        )

    def test_imported_modules_inherit_isolated_pebble_home(self):
        from agent_core import agent_chat_history, transcript_manager
        from gateway import config as gw_config

        cur = Path(os.environ["PEBBLE_HOME"]).resolve()
        self.assertEqual(Path(gw_config._DATA_HOME).resolve(), cur)
        self.assertEqual(Path(agent_chat_history._DATA_HOME).resolve(), cur)
        self.assertEqual(Path(transcript_manager.get_config_home()).resolve(), cur)

    def test_assert_safe_pebble_path_rejects_real_root(self):
        with self.assertRaises(RuntimeError):
            runtime_paths.assert_safe_pebble_path(REAL_ROOT / "gateway.token")


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                ids.add(id(node.body[0].value))
    return ids


def _const_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _const_str(node.left), _const_str(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        parts = [v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
        return "".join(parts) if parts else None
    return None


def _is_os_environ(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    )


class NoTestHardcodesPebbleHomeTest(unittest.TestCase):
    """AST static check so literal, split, or env tricks cannot reach real ~/.pebble."""

    def test_no_test_file_references_real_pebble_or_home(self):
        offenders: list[str] = []
        for path in sorted(TEST_DIR.glob("*.py")):
            if path.name == Path(__file__).name:
                continue  # this file exercises the real root intentionally
            source = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=str(path))
            doc_ids = _docstring_node_ids(tree)

            for node in ast.walk(tree):
                if id(node) in doc_ids:
                    continue
                if isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr)):
                    text = _const_str(node)
                    if text and ".pebble" in text.lower():
                        offenders.append(f"{path.name}:{getattr(node, 'lineno', '?')}: .pebble literal")
                if isinstance(node, ast.Attribute) and node.attr in ("expanduser", "home"):
                    if node.attr == "expanduser" or (
                        isinstance(node.value, ast.Name) and node.value.id == "Path"
                    ):
                        offenders.append(f"{path.name}:{node.lineno}: .{node.attr}")
                if isinstance(node, ast.Subscript) and _is_os_environ(node.value):
                    key = _const_str(node.slice)
                    if key in _HOME_ENV_KEYS:
                        offenders.append(f"{path.name}:{node.lineno}: os.environ[{key!r}]")
                if isinstance(node, ast.Call):
                    func = node.func
                    if isinstance(func, ast.Attribute) and node.args:
                        arg0 = _const_str(node.args[0])
                        if arg0 in _HOME_ENV_KEYS and (
                            (func.attr == "getenv" and isinstance(func.value, ast.Name) and func.value.id == "os")
                            or (func.attr == "get" and _is_os_environ(func.value))
                        ):
                            offenders.append(f"{path.name}:{node.lineno}: env lookup {arg0!r}")
                    if (
                        (isinstance(func, ast.Attribute) and func.attr == "reload")
                        or (isinstance(func, ast.Name) and func.id == "reload")
                    ) and node.args:
                        target_arg = node.args[0]
                        if (isinstance(target_arg, ast.Name) and target_arg.id == "runtime_paths") or (
                            isinstance(target_arg, ast.Attribute) and target_arg.attr == "runtime_paths"
                        ):
                            offenders.append(f"{path.name}:{node.lineno}: reload(runtime_paths)")
                    if (
                        isinstance(func, ast.Attribute)
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "subprocess"
                        and func.attr in ("run", "Popen", "call", "check_call", "check_output")
                    ):
                        for kw in node.keywords:
                            if kw.arg == "env" and isinstance(kw.value, ast.Dict):
                                has_unpack = any(k is None for k in kw.value.keys)
                                keys = {_const_str(k) for k in kw.value.keys if k is not None}
                                if not has_unpack and "PEBBLE_HOME" not in keys:
                                    offenders.append(
                                        f"{path.name}:{node.lineno}: subprocess env dict without PEBBLE_HOME"
                                    )
        self.assertEqual(offenders, [])


class RuntimePebbleGuardTest(unittest.TestCase):
    """PEP 578 audit hook blocks all reads, writes, deletes, and sqlite into ~/.pebble."""

    def test_audit_hook_is_active_during_tests(self):
        self.assertTrue(runtime_paths._AUDIT_HOOK_INSTALLED)

    def test_audit_hook_blocks_file_open_under_real_root(self):
        probe = REAL_ROOT / "__pebble_guard_probe__.json"
        with self.assertRaises(PermissionError):
            open(probe, "w", encoding="utf-8")
        with self.assertRaises(PermissionError):
            open(REAL_ROOT / "gateway.token", "r", encoding="utf-8")
        self.assertFalse(probe.exists())

    def test_audit_hook_blocks_sqlite_connect_to_real_root(self):
        probe_db = REAL_ROOT / "__pebble_guard_probe__.db"
        with self.assertRaises(PermissionError):
            sqlite3.connect(str(probe_db))

    def test_audit_hook_blocks_fs_mutations_and_listings_under_real_root(self):
        with self.assertRaises(PermissionError):
            os.mkdir(REAL_ROOT / "__pebble_guard_probe_dir__")
        with self.assertRaises(PermissionError):
            os.unlink(REAL_ROOT / "__pebble_nonexistent_probe__")
        with self.assertRaises(PermissionError):
            os.rename(
                REAL_ROOT / "__pebble_nonexistent_a__",
                REAL_ROOT / "__pebble_nonexistent_b__",
            )
        if REAL_ROOT.exists():
            with self.assertRaises(PermissionError):
                os.listdir(REAL_ROOT)

    def test_audit_hook_blocks_subprocess_cwd_in_real_root(self):
        if REAL_ROOT.exists():
            with self.assertRaises(PermissionError):
                subprocess.run(
                    [sys.executable, "-c", "pass"],
                    cwd=str(REAL_ROOT),
                    capture_output=True,
                )

    def test_audit_hook_allows_memory_sqlite_and_temp_home_writes(self):
        conn = sqlite3.connect(":memory:")
        conn.close()
        ok_probe = Path(os.environ["PEBBLE_HOME"]) / "__pebble_temp_probe__.txt"
        ok_probe.write_text("ok", encoding="utf-8")
        self.assertEqual(ok_probe.read_text(encoding="utf-8"), "ok")
        ok_probe.unlink()


class LauncherIsolationTest(unittest.TestCase):
    """Child processes launched directly still isolate automatically."""

    def _run_probe(self, name: str, env=None):
        probe = TEST_DIR / name
        probe.write_text(_probe_source(), encoding="utf-8")
        self.addCleanup(probe.unlink, missing_ok=True)
        return subprocess.run(
            [sys.executable, str(probe)],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )

    def test_direct_test_script_without_pebble_home_gets_temp_root(self):
        env = dict(os.environ)
        env.pop("PEBBLE_HOME", None)
        env.pop("PEBBLE_TESTING", None)
        result = self._run_probe("test_zz_direct_run_probe.py", env=env)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        printed = Path(result.stdout.strip().splitlines()[-1]).resolve()
        self.assertNotEqual(printed, REAL_ROOT.resolve())
        self.assertTrue(printed.is_relative_to(Path(tempfile.gettempdir()).resolve()))

    def test_override_pointing_at_real_pebble_is_refused(self):
        env = dict(os.environ)
        env["PEBBLE_HOME"] = str(REAL_ROOT)
        result = self._run_probe("test_zz_override_probe.py", env=env)
        self.assertNotEqual(result.returncode, 0, "guard allowed real ~/.pebble into test child")
        self.assertIn("refusing", result.stderr.lower())


class ProductionEntryIsNotATestRunTest(unittest.TestCase):
    """Production launchers keep their configured PEBBLE_HOME."""

    def test_production_entries_registered(self):
        self.assertIn("run_backend.py", runtime_paths._PRODUCTION_ENTRIES)
        self.assertIn("pebble-backend.exe", runtime_paths._PRODUCTION_ENTRIES)

    def test_run_backend_entry_keeps_configured_pebble_home(self):
        sandbox = Path(tempfile.mkdtemp(prefix="pebble-prod-"))
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        entry = sandbox / "run_backend.py"
        entry.write_text(_probe_source(), encoding="utf-8")
        fake_home = sandbox / "user_pebble"
        env = dict(os.environ)
        env.pop("PEBBLE_TESTING", None)
        env["PEBBLE_HOME"] = str(fake_home)

        result = subprocess.run(
            [sys.executable, str(entry)],
            cwd=str(sandbox),
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        printed = Path(result.stdout.strip().splitlines()[-1]).resolve()
        self.assertEqual(printed, fake_home.resolve())

    def test_uvicorn_module_entry_is_not_treated_as_test_run(self):
        self.assertIn("uvicorn", runtime_paths._PRODUCTION_MODULES)
        sandbox = Path(tempfile.mkdtemp(prefix="pebble-uvicorn-"))
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        fake_home = sandbox / "data"
        env = dict(os.environ)
        env.pop("PEBBLE_TESTING", None)
        env["PEBBLE_HOME"] = str(fake_home)
        script = (
            "import importlib.machinery, os, sys, unittest\n"
            f"sys.path.insert(0, r\"{PROJECT_ROOT}\")\n"
            'sys.modules["__main__"].__spec__ = importlib.machinery.ModuleSpec("uvicorn.__main__", None)\n'
            "from agent_core import runtime_paths\n"
            "print(runtime_paths._looks_like_test_run(), os.environ.get('PEBBLE_HOME', ''))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(sandbox),
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        last_line = result.stdout.strip().splitlines()[-1]
        is_test, printed_home = last_line.split(" ", 1)
        self.assertEqual(is_test, "False")
        self.assertEqual(Path(printed_home).resolve(), fake_home.resolve())


if __name__ == "__main__":
    unittest.main()
