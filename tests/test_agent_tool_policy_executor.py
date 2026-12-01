#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Agent tool policy: executor entry-point interception (allowlist enforced end-to-end).

Run: python tests/test_agent_tool_policy_executor.py   (exit 0 = pass)
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    passed = 0
    failed = 0

    def check(name, cond, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"[PASS] {name}")
        else:
            failed += 1
            print(f"[FAIL] {name} {detail}")

    import agent_core.agent_loader as agent_loader
    from agent_core.agent_loader import clear_agent_cache, check_agent_tool_policy
    from agent_core.tool_executor_impl import AgentToolExecutorImpl
    from agent_core.query_state_machine import ToolExecutionContext
    from gateway.permission_manager import get_permission_manager, PermissionMode

    # Keep the permission chain non-interactive (bypass only in memory).
    _mgr = get_permission_manager()
    _mgr.config_path = os.path.join(tempfile.gettempdir(), "pebble_test_permission_rules.json")
    _mgr.context.mode = PermissionMode.AUTO

    orig_agents_dir = agent_loader.AGENTS_DIR

    async def run_checks():
        ex = AgentToolExecutorImpl(project_path=ROOT)
        ctx = ToolExecutionContext(
            conversation_uuid="test-uuid",
            agent_name="readonly_agent",
            project_path=ROOT,
            cancel_event=asyncio.Event(),
        )

        # 1. browser_download must be denied at entry (never writes to disk)
        r = await ex.execute("browser_download", {"url": "https://example.com/a.pdf"}, ctx)
        check("browser_download denied at entry", r.startswith("Error:") and "allowlist" in r, f"got: {r[:120]}")

        # 2. MCP tool denied at entry
        r2 = await ex.execute("mcp__blender__look", {}, ctx)
        check("MCP tool denied at entry", r2.startswith("Error:") and "allowlist" in r, f"got: {r2[:120]}")

        # 3. execute_code denied at entry
        r3 = await ex.execute("execute_code", {"code": "print(1)", "language": "python"}, ctx)
        check("execute_code denied at entry", r3.startswith("Error:") and "allowlist" in r, f"got: {r3[:120]}")

        # 4. read_file passes policy and really executes
        target = os.path.join(ROOT, "agent_core", "agents", "code_agent.yaml")
        r4 = await ex.execute("read_file", {"file_path": target}, ctx)
        check("read_file passes policy (real read)", ("code_agent" in r4) and ("allowlist" not in r4), f"got: {r4[:150]}")

    try:
        with tempfile.TemporaryDirectory(prefix="pebble_exec_policy_") as tmp_dir:
            Path(tmp_dir, "readonly_agent.yaml").write_text(
                "name: readonly_agent\n"
                "description: Read-only agent for executor policy test\n"
                "tools:\n"
                "  enforce: true\n"
                "  allowed:\n"
                "    - read_file\n"
                "    - grep\n"
                "    - glob\n"
                "    - web_search\n"
                "    - fetch_url\n",
                encoding="utf-8",
            )
            agent_loader.AGENTS_DIR = Path(tmp_dir)
            clear_agent_cache()
            asyncio.run(run_checks())
    finally:
        agent_loader.AGENTS_DIR = orig_agents_dir
        clear_agent_cache()

    # 5. code_agent: web_search must NOT be policy-denied (empty allowlist = no filtering)
    check("code_agent web_search not policy-denied", check_agent_tool_policy("code_agent", "web_search") is None)

    print(f"\nRESULT: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
