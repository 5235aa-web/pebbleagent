#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""End-to-end tests for PowerShell background process management & `bg_process`.

Run: python tests/test_background_processes.py
"""

import asyncio
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent_core.query_state_machine import ToolExecutionContext
from agent_core.state.background_processes import (
    cleanup_session_processes,
    get_background_process_manager,
    strip_ansi,
)
from agent_core.state.tool_runtime import (
    register_output_sink,
    unregister_output_sink,
)
from agent_core.tool_concurrency import is_concurrency_safe
from agent_core.tool_definitions import get_tools_definition
from agent_core.tool_executor_impl import AgentToolExecutorImpl
from agent_core.tool_permission import get_tool_permission_info
from gateway.permission_manager import PermissionContext, PermissionManager, PermissionMode

passed = 0
failed = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {label}")
    else:
        failed += 1
        print(f"[FAIL] {label}" + (f" :: {detail}" if detail else ""))


def _extract_task_id(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("task_id:"):
            return line.split(":", 1)[1].strip()
    return ""


async def run_async_tests() -> None:
    ex = AgentToolExecutorImpl(project_path=ROOT)
    mgr = get_background_process_manager()

    # 1. Schema, concurrency, and permission metadata
    tools = {t["function"]["name"]: t["function"] for t in get_tools_definition()}
    check("bg_process present in tool schema", "bg_process" in tools)
    if "powershell" in tools:
        ps_props = tools["powershell"]["parameters"]["properties"]
        check("powershell schema has run_in_background", "run_in_background" in ps_props)
    else:
        check("powershell schema skipped cleanly on non-win32", os.name != "nt")

    check("powershell run_in_background is not concurrency-safe", not is_concurrency_safe("powershell", {"command": "Get-Process", "run_in_background": True}))
    check("bg_process is not concurrency-safe", not is_concurrency_safe("bg_process", {"action": "output", "task_id": "bg_1"}))

    perm_info = get_tool_permission_info("bg_process", {"action": "output", "task_id": "bg_123"})
    check("bg_process permission info extracts action:task_id", perm_info.permission_type == "EXEC_COMMAND" and perm_info.content == "output:bg_123", str(perm_info))

    pm = PermissionManager.__new__(PermissionManager)
    pm.context = PermissionContext(mode=PermissionMode.READONLY)
    pm._permission_service = None
    check("readonly allows bg_process list", pm.check_permission_sync("bg_process", "list")[0])
    check("readonly allows bg_process output", pm.check_permission_sync("bg_process", "output:bg_1")[0])
    check("readonly blocks bg_process input", not pm.check_permission_sync("bg_process", "input:bg_1")[0])
    check("readonly blocks bg_process kill", not pm.check_permission_sync("bg_process", "kill:bg_1")[0])

    pm.context = PermissionContext(mode=PermissionMode.MANUAL)
    check("manual allows bg_process output without ask", pm.check_permission_sync("bg_process", "output:bg_1")[0])
    check("manual requires confirmation for bg_process kill", not pm.check_permission_sync("bg_process", "kill:bg_1")[0])

    # 2. ANSI stripping & buffer helper sanity
    check("strip_ansi cleans CSI sequences", strip_ansi("\x1b[32mREADY\x1b[0m") == "READY")

    if os.name != "nt":
        print("[INFO] Skipping Windows PowerShell live process checks on non-Windows OS")
        return

    # 3. Validator must still block packaging commands in background mode
    blocked = await ex._tool_powershell("npm run build", run_in_background=True)
    check("validator blocks forbidden command even with run_in_background=True", "blocked" in blocked.lower(), blocked)

    # 4. Real background lifecycle: start -> live output -> list -> unread=empty -> input -> wait output -> session isolation -> kill
    sid_a = "test-bg-session-a"
    sid_b = "test-bg-session-b"
    live_chunks = []
    register_output_sink(sid_a, lambda tid, chunk: live_chunks.append((tid, chunk)))

    ctx_a = ToolExecutionContext(
        conversation_uuid=sid_a,
        agent_name="code_agent",
        project_path=ROOT,
        cancel_event=asyncio.Event(),
    )
    ctx_a.current_tool_id = "call_launch_1"
    ctx_b = ToolExecutionContext(
        conversation_uuid=sid_b,
        agent_name="code_agent",
        project_path=ROOT,
        cancel_event=asyncio.Event(),
    )

    script = (
        "import sys, time\n"
        "print('READY_LINE', flush=True)\n"
        "line = sys.stdin.readline().strip()\n"
        "print('ECHO:' + line, flush=True)\n"
        "time.sleep(30)\n"
    )
    ps_cmd = f"python -u -c \"{script.replace(chr(10), '; ')}\""

    try:
        t0 = time.time()
        started = await ex._tool_powershell(ps_cmd, context=ctx_a, run_in_background=True)
        elapsed = time.time() - t0
        task_id = _extract_task_id(started)
        check("background powershell returned quickly (<4s)", elapsed < 4.0, f"elapsed={elapsed:.2f}s")
        check("background start header returned", "[Background Process Started]" in started and bool(task_id), started)
        check("startup output captured READY_LINE", "READY_LINE" in started, started)
        check("live output sink received startup chunk", any("READY_LINE" in c for _, c in live_chunks), str(live_chunks))

        # Incremental cursor already consumed startup output
        out_empty = await ex._tool_bg_process(action="output", task_id=task_id, context=ctx_a)
        check("immediate second output read has no duplicate startup lines", "READY_LINE" not in out_empty and "(no new output)" in out_empty, out_empty)

        # List shows running process
        listed = await ex._tool_bg_process(action="list", context=ctx_a)
        check("list shows running background task", task_id in listed and "status=running" in listed, listed)

        # Session B isolation
        cross_out = await ex._tool_bg_process(action="output", task_id=task_id, context=ctx_b)
        check("other session cannot read task_id", "not found" in cross_out.lower(), cross_out)
        cross_kill = await ex._tool_bg_process(action="kill", task_id=task_id, context=ctx_b)
        check("other session cannot kill task_id", "not found" in cross_kill.lower(), cross_kill)

        # Send stdin and capture echo output
        inp_res = await ex._tool_bg_process(action="input", task_id=task_id, input_text="hello_world", context=ctx_a)
        if "ECHO:hello_world" not in inp_res:
            out_after = await ex._tool_bg_process(action="output", task_id=task_id, wait_ms=2000, context=ctx_a)
            combined = inp_res + "\n" + out_after
        else:
            combined = inp_res
        check("stdin input triggers echoed output", "ECHO:hello_world" in combined, combined)

        # Kill running process tree
        killed = await ex._tool_bg_process(action="kill", task_id=task_id, context=ctx_a)
        check("kill terminates background process", "[Background Process Terminated]" in killed, killed)
        entry = mgr.get(sid_a, task_id)
        check("killed process is no longer running", entry is not None and not entry.is_running())

        # Immediate non-zero exit during startup probe
        crash_cmd = "Write-Output 'startup_boom'; exit 3"
        crashed = await ex._tool_powershell(crash_cmd, context=ctx_a, run_in_background=True)
        check("immediate non-zero crash reports Error", crashed.startswith("Error:") and "exit_code=3" in crashed and "startup_boom" in crashed, crashed)

        # Session cleanup kills any active background processes
        sleep_cmd = "python -u -c \"import time; print('SLEEPING', flush=True); time.sleep(30)\""
        started2 = await ex._tool_powershell(sleep_cmd, context=ctx_a, run_in_background=True)
        tid2 = _extract_task_id(started2)
        entry2 = mgr.get(sid_a, tid2)
        check("second task running before cleanup", entry2 is not None and entry2.is_running(), started2)
        cleaned = cleanup_session_processes(sid_a)
        check("cleanup_session_processes killed active process", cleaned >= 1 and not entry2.is_running() and mgr.get(sid_a, tid2) is None)
    finally:
        unregister_output_sink(sid_a)
        cleanup_session_processes(sid_a)
        cleanup_session_processes(sid_b)


def main() -> int:
    asyncio.run(run_async_tests())
    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
