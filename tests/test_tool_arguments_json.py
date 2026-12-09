#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Ensure tool_calls[].function.arguments always stays valid JSON.

Covers:
1. ensure_valid_json_arguments fast-path preservation, empty/broken repair,
   and structure-preserving truncation under max_chars.
2. AgentChatServiceV2._build_and_sanitize_tool_calls normalizing empty/bad args.
3. AgentChatServiceV2._sanitize_messages repairing invalid args without mutating input.
4. agent_chat_history._expand_assistant_context_message keeping >1000-char tool
   inputs valid JSON instead of breaking syntax with raw string truncation.

Run: python tests/test_tool_arguments_json.py   (exit 0 = pass)
"""
import json
import os
import sys

os.environ["PEBBLE_TESTING"] = "1"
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
            print(f"[FAIL] {name}  {detail}")

    from agent_core.safe_json import ensure_valid_json_arguments
    from agent_core.agent_chat_service_v2 import AgentChatServiceV2
    from agent_core.agent_chat_history import (
        MAX_TOOL_INPUT_CONTEXT_CHARS,
        _expand_assistant_context_message,
    )

    # 1) ensure_valid_json_arguments
    verbatim = '{ "b": 1, "a": "hello" }'
    check(
        "fast path preserves valid JSON byte-for-byte",
        ensure_valid_json_arguments(verbatim) == verbatim,
    )
    check("empty string -> '{}'", ensure_valid_json_arguments("") == "{}")
    check("whitespace -> '{}'", ensure_valid_json_arguments("   \n ") == "{}")
    check("None -> '{}'", ensure_valid_json_arguments(None) == "{}")

    illegal_escape = '{"pattern": "\\w+"}'
    fixed_escape = ensure_valid_json_arguments(illegal_escape)
    check(
        "illegal escape repaired to valid JSON",
        json.loads(fixed_escape) == {"pattern": r"\w+"},
        f"got {fixed_escape!r}",
    )

    broken = '{"path": "foo.py", "content": "unterminated'
    repaired_broken = ensure_valid_json_arguments(broken)
    parsed_broken = json.loads(repaired_broken)
    check(
        "unparseable string wrapped as valid JSON",
        isinstance(parsed_broken, dict) and "_invalid_arguments" in parsed_broken,
        f"got {repaired_broken!r}",
    )

    huge_dict = {
        "file_path": "E:/pebbleagent/app.py",
        "content": "x" * 3000,
    }
    shrunk = ensure_valid_json_arguments(json.dumps(huge_dict), max_chars=MAX_TOOL_INPUT_CONTEXT_CHARS)
    parsed_shrunk = json.loads(shrunk)
    check(
        "oversized JSON shrunk within max_chars and still valid JSON",
        len(shrunk) <= MAX_TOOL_INPUT_CONTEXT_CHARS
        and isinstance(parsed_shrunk, dict)
        and parsed_shrunk.get("file_path") == "E:/pebbleagent/app.py",
        f"len={len(shrunk)} parsed={parsed_shrunk}",
    )

    huge_list = json.dumps(["item_" + str(i) for i in range(400)])
    shrunk_list = ensure_valid_json_arguments(huge_list, max_chars=200)
    check(
        "oversized non-dict JSON falls back to valid JSON within budget",
        len(shrunk_list) <= 200 and isinstance(json.loads(shrunk_list), dict),
        f"len={len(shrunk_list)} val={shrunk_list!r}",
    )

    # 2) _build_and_sanitize_tool_calls
    svc = AgentChatServiceV2.__new__(AgentChatServiceV2)
    tools = [
        {"type": "function", "function": {"name": "list_files"}},
        {"type": "function", "function": {"name": "read_file"}},
    ]
    chunks = {
        0: {"id": "c1", "type": "function", "function": {"name": "list_files", "arguments": ""}},
        1: {"id": "c2", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.py"'}},
        2: {"id": "c3", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"b.py"}'}},
    }
    built = svc._build_and_sanitize_tool_calls(chunks, tools)
    check("build: empty arguments normalized to '{}'", built[0]["function"]["arguments"] == "{}")
    check(
        "build: broken arguments normalized to valid JSON",
        isinstance(json.loads(built[1]["function"]["arguments"]), dict),
        f"got {built[1]['function']['arguments']!r}",
    )
    check(
        "build: valid arguments untouched",
        built[2]["function"]["arguments"] == '{"path":"b.py"}',
    )

    # 3) _sanitize_messages (non-mutating)
    orig_bad_tc = {"id": "tc1", "type": "function", "function": {"name": "list_files", "arguments": ""}}
    orig_good_tc = {"id": "tc2", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"x"}'}}
    orig_msg = {"role": "assistant", "tool_calls": [orig_bad_tc, orig_good_tc]}
    sanitized = svc._sanitize_messages([orig_msg])
    check(
        "sanitize: input tool_call not mutated",
        orig_bad_tc["function"]["arguments"] == "",
    )
    check(
        "sanitize: output bad arguments repaired to '{}'",
        sanitized[0]["tool_calls"][0]["function"]["arguments"] == "{}",
    )
    check(
        "sanitize: valid tool_call preserved",
        sanitized[0]["tool_calls"][1] is orig_good_tc,
    )

    # 4) _expand_assistant_context_message with >1000-char tool input
    long_input = json.dumps({"file_path": "E:/pebbleagent/main.py", "content": "line\n" * 600})
    msg_row = {
        "id": 42,
        "content": "",
        "reasoning_content": None,
        "execution_order": json.dumps([
            {
                "type": "tool",
                "order": 0,
                "tool_info": {
                    "id": "call_long_1",
                    "name": "write_file",
                    "input": long_input,
                    "output": "ok",
                },
            }
        ]),
    }
    expanded = _expand_assistant_context_message(msg_row, include_reasoning=False)
    tc_args = expanded[0]["tool_calls"][0]["function"]["arguments"]
    parsed_tc_args = json.loads(tc_args)
    check(
        "history expand: long tool_input remains valid JSON within limit",
        len(tc_args) <= MAX_TOOL_INPUT_CONTEXT_CHARS
        and parsed_tc_args.get("file_path") == "E:/pebbleagent/main.py",
        f"len={len(tc_args)} args={tc_args[:120]!r}",
    )

    print(f"\nPassed: {passed}, Failed: {failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
