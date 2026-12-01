#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Agent tool policy: allowlist enforcement (YAML load + filter + policy check).

Run: python tests/test_agent_tool_policy.py   (exit 0 = pass)
"""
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
    from agent_core.agent_loader import (
        load_agent_yaml,
        filter_tools_for_agent,
        check_agent_tool_policy,
        clear_agent_cache,
    )

    expected_internal = {
        "read_file", "grep", "glob",
        "web_search", "fetch_url",
    }
    expected_mcp = {
        "mcp__github__get_file_contents",
        "mcp__chrome_devtools__list_pages",
    }
    expected_allowed = expected_internal | expected_mcp

    # ============ 1. real code_agent.yaml loads with empty allowlist ============
    clear_agent_cache()
    code_def = load_agent_yaml("code_agent")
    check("code_agent loaded", code_def is not None)
    check(
        "code_agent enforce=True",
        code_def is not None and code_def.tools.enforce is True,
        f"got {getattr(code_def.tools, 'enforce', None) if code_def else None}",
    )
    check(
        "code_agent has empty allowlist",
        code_def is not None and code_def.tools.allowed == [],
        f"got {getattr(code_def.tools, 'allowed', None) if code_def else None}",
    )

    fake_tools = [
        {"type": "function", "function": {"name": "read_file"}},
        {"type": "function", "function": {"name": "web_search"}},
        {"type": "function", "function": {"name": "mcp__blender__look"}},
        {"type": "function", "function": {"name": "execute_code"}},
        {"type": "function", "function": {"name": "write_file"}},
        {"type": "function", "function": {"name": "grep"}},
        {"type": "function", "function": {"name": "edit_file"}},
        {"type": "function", "function": {"name": "clarify"}},
    ]
    filtered2 = filter_tools_for_agent(fake_tools, code_def)
    check("code_agent unaffected (passthrough)", len(filtered2) == len(fake_tools), f"got {len(filtered2)}")

    filtered3 = filter_tools_for_agent(fake_tools, None)
    check("agent_def=None passthrough", len(filtered3) == len(fake_tools))

    # ============ 2. allowlist YAML enforcement via synthetic restricted agent ============
    orig_agents_dir = agent_loader.AGENTS_DIR
    try:
        with tempfile.TemporaryDirectory(prefix="pebble_policy_") as tmp_dir:
            agent_loader.AGENTS_DIR = Path(tmp_dir)
            allowed_yaml = "\n".join(f"    - {t}" for t in sorted(expected_allowed))
            Path(tmp_dir, "readonly_agent.yaml").write_text(
                f"name: readonly_agent\n"
                f"description: Read-only agent for policy verification\n"
                f"tools:\n"
                f"  enforce: true\n"
                f"  allowed:\n"
                f"{allowed_yaml}\n",
                encoding="utf-8",
            )

            clear_agent_cache()
            defn = load_agent_yaml("readonly_agent")
            check("readonly_agent loaded", defn is not None)
            check(
                "enforce=True",
                defn is not None and defn.tools.enforce is True,
                f"got {getattr(defn.tools, 'enforce', None) if defn else None}",
            )
            check(
                "allowed == expected allowlist",
                defn is not None and set(defn.tools.allowed) == expected_allowed,
                f"diff: {sorted(set(defn.tools.allowed) ^ expected_allowed) if defn else None}",
            )

            filtered = filter_tools_for_agent(fake_tools, defn)
            names = sorted(t["function"]["name"] for t in filtered)
            check(
                "filtered == allowlist intersection",
                names == ["grep", "read_file", "web_search"],
                f"got {names}",
            )

            clear_agent_cache()
            for t in sorted(expected_internal):
                check(f"readonly_agent + {t} -> allowed", check_agent_tool_policy("readonly_agent", t) is None)
            for t in ["write_file", "edit_file", "delete_file", "execute_code", "powershell", "browser_download", "clarify"]:
                check(f"readonly_agent + {t} -> denied", check_agent_tool_policy("readonly_agent", t) is not None)
            r2 = check_agent_tool_policy("readonly_agent", "mcp__blender__look")
            check("readonly_agent + MCP tool -> denied", r2 is not None, f"got {r2}")
            r3 = check_agent_tool_policy("readonly_agent", "execute_code")
            check("readonly_agent + execute_code -> denied", r3 is not None, f"got {r3}")

            from agent_core.tool_definitions import get_tools_definition

            all_tools = get_tools_definition()
            all_names = [t["function"]["name"] for t in all_tools]
            print(f"[INFO] total base tools: {len(all_names)}")
            filtered_real = filter_tools_for_agent(all_tools, defn)
            real_names = sorted(t["function"]["name"] for t in filtered_real)
            check(
                "real full list -> filtered == internal allowlist",
                real_names == sorted(expected_internal),
                f"got {real_names}",
            )
            missing = expected_internal - set(all_names)
            check("internal allowlist tools exist in full list", not missing, f"missing {missing}")
            for probe in ["execute_code", "powershell", "browser_download", "clarify"]:
                check(f"full list contains {probe} (will be filtered out)", probe in all_names)
    finally:
        agent_loader.AGENTS_DIR = orig_agents_dir
        clear_agent_cache()

    check(
        "code_agent + web_search -> allowed (empty allowlist, no filtering)",
        check_agent_tool_policy("code_agent", "web_search") is None,
    )
    check("empty agent -> allowed", check_agent_tool_policy("", "web_search") is None)
    check("unknown agent -> allowed", check_agent_tool_policy("nonexistent_agent", "web_search") is None)

    print(f"\nRESULT: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
