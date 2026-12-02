#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Agent tool policy: AgentChatServiceV2._get_tools_definition applies the agent filter end-to-end.

Run: python tests/test_agent_tool_policy_schema.py   (exit 0 = pass)
"""
import os
import sys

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

    from agent_core.agent_chat_service_v2 import AgentChatServiceV2
    from agent_core.agent_loader import (
        AgentDefinition,
        ToolPermissions,
        clear_agent_cache,
        load_agent_yaml,
    )
    from agent_core.tool_definitions import get_tools_definition

    clear_agent_cache()
    code_def = load_agent_yaml("code_agent")
    restricted_def = AgentDefinition(
        name="readonly_agent",
        description="Read-only policy verification agent",
        tools=ToolPermissions(
            enforce=True,
            allowed=["read_file", "grep", "glob", "browser", "fetch_url"],
        ),
    )

    # Bypass __init__ (no full service boot needed); only attrs used by _get_tools_definition
    svc = AgentChatServiceV2.__new__(AgentChatServiceV2)
    svc._mcp_initialized = False
    svc._mcp_manager = None

    # 1. restricted agent: schema filtered by allowlist
    base_names = {t["function"]["name"] for t in get_tools_definition()}
    result = svc._get_tools_definition(restricted_def)
    names = {t["function"]["name"] for t in result}
    print(f"[INFO] restricted schema tool count: {len(names)}")

    allowed_internal = {t for t in restricted_def.tools.allowed if t in base_names}
    missing = sorted(allowed_internal - names)
    check("restricted schema includes every allowed internal tool", not missing, f"missing {missing}")

    forbidden = {
        "write_file", "edit_file", "delete_file", "move_file",
        "execute_code", "powershell",
        "browser_download",
    }
    leaked = sorted(forbidden & names)
    check("restricted schema excludes write and exec tools", not leaked, f"leaked {leaked}")

    # 2. code_agent: empty allowlist -> no filtering (full list)
    result2 = svc._get_tools_definition(code_def)
    names2 = {t["function"]["name"] for t in result2}
    print(f"[INFO] code_agent schema tool count: {len(names2)}")
    check("code_agent schema includes every base tool", base_names <= names2,
          f"missing {sorted(base_names - names2)}")
    check("code_agent schema includes browser", "browser" in names2)
    check("code_agent schema excludes removed web_search", "web_search" not in names2)

    # 3. no agent_def: unfiltered (backward compatible)
    result3 = svc._get_tools_definition(None)
    check("no agent_def -> unfiltered", len(result3) == len(names2), f"{len(result3)} vs {len(names2)}")

    print(f"\nRESULT: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
