#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Regression tests for multi-language LspManager, discovery, and lsp diagnostics action.

Run: python tests/test_lsp_manager_and_diagnostics.py   (exit 0 = pass)
"""
import asyncio
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent_core import lsp_client as lsp_mod
from agent_core import tool_definitions
from agent_core.tool_executor_impl import AgentToolExecutorImpl
from agent_core.tool_impl.registry import TOOL_HANDLERS

passed = 0
failed = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {label}")
    else:
        failed += 1
        print(f"[FAIL] {label} {detail}")


async def run_tests() -> int:
    tmp = tempfile.mkdtemp(prefix="pebble-lsp-mgr-")
    orig_which = lsp_mod.shutil.which
    orig_find_server = lsp_mod.find_available_lsp_server
    orig_init = lsp_mod.LspClient.initialize
    orig_shutdown = lsp_mod.LspClient.shutdown
    orig_manager = lsp_mod._lsp_manager
    orig_is_lsp = tool_definitions._is_lsp_schema_enabled

    try:
        # ---- 1. Extension & project language detection ----
        check("ext .py -> python", lsp_mod.get_language_group_for_file("a/b.py") == "python")
        check("ext .tsx -> typescript", lsp_mod.get_language_group_for_file("App.tsx") == "typescript")
        check("ext .mjs -> typescript", lsp_mod.get_language_group_for_file("mod.mjs") == "typescript")
        check("ext .rs -> rust", lsp_mod.get_language_group_for_file("src/main.rs") == "rust")
        check("ext .go -> go", lsp_mod.get_language_group_for_file("cmd/server.go") == "go")
        check("ext .cpp -> cpp", lsp_mod.get_language_group_for_file("engine.cpp") == "cpp")
        check("ext .md -> None", lsp_mod.get_language_group_for_file("README.md") is None)
        check("bare ext .ts -> typescript", lsp_mod.get_language_group_for_file(".ts") == "typescript")

        proj_a = os.path.join(tmp, "proj_a")
        proj_b = os.path.join(tmp, "proj_b")
        os.makedirs(os.path.join(proj_a, "node_modules", ".bin"), exist_ok=True)
        os.makedirs(proj_b, exist_ok=True)
        with open(os.path.join(proj_a, "package.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with open(os.path.join(proj_a, "Cargo.toml"), "w", encoding="utf-8") as f:
            f.write("[package]\nname='x'\n")
        detected = lsp_mod.detect_project_language_groups(proj_a)
        check(
            "detect_project_language_groups detects typescript and rust",
            "typescript" in detected and "rust" in detected,
            str(detected),
        )

        # ---- 2. Discovery: local node_modules/.bin & no npx auto-install ----
        vtsls_name = "vtsls.cmd" if os.name == "nt" else "vtsls"
        local_vtsls = os.path.join(proj_a, "node_modules", ".bin", vtsls_name)
        with open(local_vtsls, "w", encoding="utf-8") as f:
            f.write("stub")

        lsp_mod.shutil.which = lambda cmd: "/usr/bin/npx" if cmd == "npx" else (
            f"/usr/bin/{cmd}" if cmd in ("rust-analyzer", "gopls", "clangd") else None
        )
        ts_cfg = lsp_mod.find_available_lsp_server("typescript", project_path=proj_a)
        check(
            "find_available_lsp_server prefers local vtsls without falling back to npx",
            ts_cfg is not None and ts_cfg["name"] == "vtsls" and ts_cfg["command"] == local_vtsls,
            str(ts_cfg),
        )
        ts_none = lsp_mod.find_available_lsp_server("typescript", project_path=proj_b)
        check(
            "find_available_lsp_server does not synthesize npx -y when TS LSP missing",
            ts_none is None,
            str(ts_none),
        )
        check(
            "find_available_lsp_server discovers rust/go/cpp",
            (lsp_mod.find_available_lsp_server("rust") or {}).get("name") == "rust-analyzer"
            and (lsp_mod.find_available_lsp_server("go") or {}).get("name") == "gopls"
            and (lsp_mod.find_available_lsp_server("cpp") or {}).get("name") == "clangd",
        )

        # ---- 2b. Frozen PyInstaller binary must never fall back to sys.executable -m ----
        orig_frozen = getattr(sys, "frozen", None)
        orig_find_spec = lsp_mod.importlib.util.find_spec
        try:
            sys.frozen = True
            lsp_mod.importlib.util.find_spec = lambda name: object() if name in ("jedi_language_server", "pylsp") else None
            py_frozen_none = lsp_mod.find_available_lsp_server("python", project_path=proj_b)
            check(
                "frozen binary does not resolve python LSP to sys.executable",
                py_frozen_none is None,
                str(py_frozen_none),
            )
            venv_sub = "Scripts" if os.name == "nt" else "bin"
            jedi_bin = "jedi-language-server.exe" if os.name == "nt" else "jedi-language-server"
            venv_dir = os.path.join(proj_b, ".venv", venv_sub)
            os.makedirs(venv_dir, exist_ok=True)
            jedi_path = os.path.join(venv_dir, jedi_bin)
            with open(jedi_path, "w", encoding="utf-8") as f:
                f.write("stub")
            py_frozen_venv = lsp_mod.find_available_lsp_server("python", project_path=proj_b)
            check(
                "frozen binary discovers project .venv jedi-language-server executable",
                py_frozen_venv is not None
                and py_frozen_venv["name"] == "jedi-language-server"
                and py_frozen_venv["command"] == jedi_path
                and py_frozen_venv["args"] == [],
                str(py_frozen_venv),
            )
        finally:
            lsp_mod.importlib.util.find_spec = orig_find_spec
            if orig_frozen is None:
                if hasattr(sys, "frozen"):
                    delattr(sys, "frozen")
            else:
                sys.frozen = orig_frozen

        # ---- 3. LspManager multi-project & multi-language lifecycle ----
        init_calls = []

        async def fake_initialize(self, project_path, language_group=None, server_config=None):
            await asyncio.sleep(0.01)
            lang = language_group or self._language_group
            init_calls.append((os.path.abspath(project_path), lang))
            self._language_group = lang
            self._project_path = os.path.abspath(project_path)
            self._server_config = server_config
            self._state.initialized = True
            self._state.connected = True
            self._state.server_name = (server_config or {}).get("name", lang)
            self._state.server_display_name = (server_config or {}).get("display_name", lang)
            return True

        async def fake_shutdown(self):
            self._state.initialized = False
            self._state.connected = False

        lsp_mod.find_available_lsp_server = lambda language_group="python", project_path=None: {
            "name": f"mock-{language_group}",
            "display_name": f"Mock {language_group}",
            "type": "binary",
            "command": f"mock-{language_group}",
            "args": [],
            "language_group": language_group,
        }
        lsp_mod.LspClient.initialize = fake_initialize
        lsp_mod.LspClient.shutdown = fake_shutdown

        mgr = lsp_mod.LspManager()
        lsp_mod._lsp_manager = mgr

        # Concurrent requests for same (proj_a, python) must initialize once
        c1, c2 = await asyncio.gather(
            mgr.get_client(proj_a, "python"),
            mgr.get_client(proj_a, "python"),
        )
        c_ts = await mgr.get_client_for_file(proj_a, os.path.join(proj_a, "index.ts"))
        c_py_b = await mgr.get_client(proj_b, "python")

        check("concurrent get_client shares single client", c1 is c2 and c1 is not None)
        check("different language in same project gets separate client", c_ts is not None and c_ts is not c1)
        check("different project gets separate client", c_py_b is not None and c_py_b is not c1)
        check("init called once per unique (project, language)", len(init_calls) == 3, str(init_calls))

        # Disconnected client is recycled automatically
        c1._state.connected = False
        c1_re = await mgr.get_client(proj_a, "python")
        check("disconnected client is replaced", c1_re is not None and c1_re is not c1)

        # ---- 4. report_diagnostics severity filtering & safe non-UTF8 reading ----
        sample_diags = [
            {"severity": 2, "range": {"start": {"line": 0, "character": 0}}, "message": "unused var"},
            {"severity": 1, "range": {"start": {"line": 4, "character": 2}}, "message": "type mismatch"},
        ]
        err_only = lsp_mod.LspClient.report_diagnostics("app.ts", sample_diags, include_warnings=False)
        all_sev = lsp_mod.LspClient.report_diagnostics("app.ts", sample_diags, include_warnings=True)
        check("report_diagnostics default omits warnings", "ERROR [5:3] type mismatch" in err_only and "WARN" not in err_only, err_only)
        check("report_diagnostics include_warnings=True shows ERROR and WARN", "ERROR [5:3]" in all_sev and "WARN [1:1]" in all_sev, all_sev)

        gbk_py = os.path.join(proj_a, "gbk_mod.py")
        with open(gbk_py, "wb") as f:
            f.write("# 中文注释\nx = 1\n".encode("gbk"))
        check("LspClient._read_text_safe decodes GBK", "中文注释" in (lsp_mod.LspClient._read_text_safe(gbk_py) or ""))

        # ---- 5. lsp tool diagnostics & workspace_symbol across languages ----
        ts_file = os.path.join(proj_a, "app.ts")
        py_file = os.path.join(proj_a, "mod.py")
        with open(ts_file, "w", encoding="utf-8") as f:
            f.write("const x: number = 'bad';\n")
        with open(py_file, "w", encoding="utf-8") as f:
            f.write("def hello():\n    pass\n")

        async def fake_touch(self, fp):
            return True

        async def fake_wait(self, fp, timeout=3.0):
            return sample_diags

        c_ts.touch_file = fake_touch.__get__(c_ts, lsp_mod.LspClient)
        c_ts.wait_for_diagnostics = fake_wait.__get__(c_ts, lsp_mod.LspClient)
        c1_re._diagnostics[os.path.normpath(py_file)] = [
            {"severity": 1, "range": {"start": {"line": 1, "character": 4}}, "message": "py err"}
        ]
        c_ts._diagnostics[os.path.normpath(ts_file)] = sample_diags

        ex = AgentToolExecutorImpl(project_path=proj_a)
        r_diag_all = await TOOL_HANDLERS["lsp"](ex, {
            "action": "diagnostics",
            "file_path": "app.ts",
            "severity": "all",
        }, None)
        check(
            "lsp diagnostics single-file severity=all includes ERROR and WARN",
            "ERROR [5:3] type mismatch" in r_diag_all and "WARN [1:1] unused var" in r_diag_all,
            r_diag_all,
        )

        r_diag_err = await TOOL_HANDLERS["lsp"](ex, {
            "action": "diagnostics",
            "file_path": "app.ts",
            "severity": "error",
        }, None)
        check(
            "lsp diagnostics single-file severity=error excludes WARN",
            "ERROR [5:3] type mismatch" in r_diag_err and "WARN" not in r_diag_err,
            r_diag_err,
        )

        r_diag_ws = await TOOL_HANDLERS["lsp"](ex, {"action": "diagnostics"}, None)
        check(
            "lsp diagnostics without file_path aggregates cached diagnostics across languages",
            "mod.py" in r_diag_ws and "app.ts" in r_diag_ws and "py err" in r_diag_ws and "type mismatch" in r_diag_ws,
            r_diag_ws,
        )

        async def fake_ws_sym_py(query=""):
            return [lsp_mod.LspSymbolInfo("py_fn", 12, "Function", py_file, 1, 1, uri=lsp_mod.path_to_uri(py_file))]

        async def fake_ws_sym_ts(query=""):
            return [lsp_mod.LspSymbolInfo("tsFn", 12, "Function", ts_file, 1, 1, uri=lsp_mod.path_to_uri(ts_file))]

        c1_re.workspace_symbol = fake_ws_sym_py
        c_ts.workspace_symbol = fake_ws_sym_ts
        r_ws_sym = await TOOL_HANDLERS["lsp"](ex, {"action": "workspace_symbol", "query": "fn"}, None)
        check(
            "lsp workspace_symbol aggregates symbols across active project languages",
            "py_fn" in r_ws_sym and "tsFn" in r_ws_sym,
            r_ws_sym,
        )

        # ---- 6. Schema checks ----
        tool_definitions._is_lsp_schema_enabled = lambda: True
        lsp_schema = next(t for t in tool_definitions.get_tools_definition() if t["function"]["name"] == "lsp")
        actions = lsp_schema["function"]["parameters"]["properties"]["action"]["enum"]
        check("lsp schema includes diagnostics and excludes rename", "diagnostics" in actions and "rename" not in actions, str(actions))
        check("lsp schema exposes severity parameter", "severity" in lsp_schema["function"]["parameters"]["properties"])

        await mgr.shutdown_all()
        check("shutdown_all clears managed clients", len(mgr.get_active_clients()) == 0)

    finally:
        lsp_mod.shutil.which = orig_which
        lsp_mod.find_available_lsp_server = orig_find_server
        lsp_mod.LspClient.initialize = orig_init
        lsp_mod.LspClient.shutdown = orig_shutdown
        lsp_mod._lsp_manager = orig_manager
        tool_definitions._is_lsp_schema_enabled = orig_is_lsp
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_tests()))
