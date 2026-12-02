#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Context breakdown persistence, usage.stats hydration, compaction update, and image token counting tests.

Run: python tests/test_context_breakdown.py   (exit 0 = pass)
"""
import os
import shutil
import sys
import tempfile
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TMP = tempfile.mkdtemp(prefix="pebble_ctx_breakdown_")
os.environ["PEBBLE_HOME"] = TMP
os.environ["PEBBLE_CONFIG_DIR"] = TMP

import agent_core.agent_chat_history as history  # noqa: E402
from agent_core.agent_chat_service_v2 import count_messages_tokens, count_tokens  # noqa: E402
import gateway.server as sv  # noqa: E402

passed = 0
failed = 0


def check(label, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {label}")
    else:
        failed += 1
        print(f"[FAIL] {label} {detail}")


def main() -> int:
    try:
        sid = str(uuid.uuid4())
        conv = history.create_agent_conversation("u1", "code_agent", title="ctx test", uuid=sid)
        cid = conv["conversation_id"]

        breakdown = {"system_base": 1200, "skills": 800, "tools": 1500, "messages": 4200}
        tool_results = [{"name": "read_file", "calls": 2, "tokens": 900}]
        history.save_conversation_context_snapshot(cid, breakdown, tool_results)

        snap = history.get_conversation_context_snapshot(cid)
        check("snapshot saved and loaded", snap == {"context_breakdown": breakdown, "tool_results": tool_results}, f"got {snap}")

        resp = sv.handle_request("usage.stats", {"range": "session", "session_id": sid}, "ctx-1")
        res = (resp or {}).get("result") or {}
        check("usage.stats returns persisted context_breakdown", res.get("context_breakdown") == breakdown, f"got {res}")
        check("usage.stats returns persisted tool_results", res.get("tool_results") == tool_results, f"got {res}")

        history.update_conversation_context_messages(cid, 950)
        resp2 = sv.handle_request("usage.stats", {"range": "session", "session_id": sid}, "ctx-2")
        res2 = (resp2 or {}).get("result") or {}
        expected_bd = {"system_base": 1200, "skills": 800, "tools": 1500, "messages": 950}
        check("compaction updates messages share and preserves overhead", res2.get("context_breakdown") == expected_bd, f"got {res2}")
        check("compaction clears per-turn tool_results", res2.get("tool_results") == [], f"got {res2}")

        txt_only = count_messages_tokens([{"role": "user", "content": [{"type": "text", "text": "hello"}]}])
        with_low_img = count_messages_tokens([{"role": "user", "content": [{"type": "text", "text": "hello"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc", "detail": "low"}}]}])
        with_high_img = count_messages_tokens([{"role": "user", "content": [{"type": "text", "text": "hello"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc", "detail": "high"}}]}])
        check("count_messages_tokens skips system role", count_messages_tokens([{"role": "system", "content": "ignore me"}]) == 0)
        check("count_messages_tokens accounts for low-detail image", with_low_img == txt_only + 85, f"txt={txt_only}, low={with_low_img}")
        check("count_messages_tokens accounts for high-detail image", with_high_img == txt_only + 765, f"txt={txt_only}, high={with_high_img}")
        check("count_tokens non-empty", count_tokens("hello") > 0)

        print(f"\nRESULT: PASS={passed} FAIL={failed}")
        return 1 if failed else 0
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
