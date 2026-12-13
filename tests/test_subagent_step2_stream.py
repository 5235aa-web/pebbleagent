#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 2 tests for subagent runtime sink streaming, transcript persistence, and session.subagents RPC.

Run: python tests/test_subagent_step2_stream.py   (exit 0 = pass)
"""
import asyncio
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

os.environ.setdefault("PEBBLE_TESTING", "1")
from agent_core.runtime_paths import ensure_test_data_home
ensure_test_data_home()

from agent_core.query_state_machine import ToolExecutionContext
from agent_core.state.tool_runtime import (
    emit_subagent_event,
    register_subagent_sink,
    unregister_subagent_sink,
)
from agent_core.tool_executor_impl import AgentToolExecutorImpl
from agent_core.tool_impl import subagent as sub_mod
from gateway.rpc.session import handle as handle_session_rpc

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


class _FakeStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self._idx = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._idx >= len(self._chunks):
            raise StopAsyncIteration
        item = self._chunks[self._idx]
        self._idx += 1
        return item


def _chunk(content=None, reasoning=None, tool_calls=None, finish_reason=None, usage=None):
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(
            content=content, reasoning_content=reasoning, tool_calls=tool_calls
        ), finish_reason=finish_reason)],
        usage=usage,
    )


def _tc(index, tc_id=None, name=None, arguments=None):
    return SimpleNamespace(index=index, id=tc_id, function=SimpleNamespace(name=name, arguments=arguments))


async def run_tests() -> int:
    tmp = tempfile.mkdtemp(prefix="pebble-subagent-step2-")
    orig_create_client = sub_mod._create_subagent_client

    try:
        # 1. Runtime sink registration / emission / unregistration
        sink_events = []
        register_subagent_sink("sess-sink", lambda p: sink_events.append(p))
        emit_subagent_event("sess-sink", {"step_type": "start"})
        unregister_subagent_sink("sess-sink")
        emit_subagent_event("sess-sink", {"step_type": "after"})
        check("runtime sink receives while registered and stops after unregister", len(sink_events) == 1 and sink_events[0]["step_type"] == "start", str(sink_events))

        # 2. Subagent streams to runtime sink with parent_tool_call_id and persists steps
        with open(os.path.join(tmp, "notes.txt"), "w", encoding="utf-8") as f:
            f.write("hello subagent\n")

        round_n = {"n": 0}

        class _FakeCompletions:
            async def create(self, **kwargs):
                round_n["n"] += 1
                if round_n["n"] == 1:
                    return _FakeStream([
                        _chunk(reasoning="Plan: read notes.txt"),
                        _chunk(tool_calls=[_tc(0, "c_read", "read_file", '{"file_path":"notes.txt"}')]),
                        _chunk(finish_reason="tool_calls"),
                    ])
                return _FakeStream([
                    _chunk(
                        content="notes.txt:1 has `hello subagent`.",
                        finish_reason="stop",
                        usage=SimpleNamespace(prompt_tokens=80, completion_tokens=15),
                    )
                ])

        class _FakeClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=_FakeCompletions())

            async def close(self):
                return None

        sub_mod._create_subagent_client = lambda cfg, sid="": _FakeClient()

        live_events = []
        sid = "sess-step2-live"
        register_subagent_sink(sid, lambda p: live_events.append(p))
        try:
            ex = AgentToolExecutorImpl(project_path=tmp)
            ctx = ToolExecutionContext(
                conversation_uuid=sid,
                agent_name="code_agent",
                project_path=tmp,
                cancel_event=asyncio.Event(),
                current_tool_id="parent_tc_99",
                parent_llm_config={"api_key": "k", "base_url": "http://localhost:1", "model": "fast-model"},
                parent_model="fast-model",
            )
            out = await ex._tool_subagent(agent="explore", task="Inspect notes.txt", context=ctx)
        finally:
            unregister_subagent_sink(sid)

        check("subagent completed cleanly", out.startswith("[Subagent: explore | completed"), out)
        check(
            "runtime sink captured start/thinking/tool/text/complete with parent_tool_call_id",
            len(live_events) >= 5
            and all(e.get("parent_tool_call_id") == "parent_tc_99" for e in live_events)
            and all(e.get("session_id") == sid for e in live_events)
            and {"start", "thinking", "tool", "text", "complete"} <= {e.get("step_type") for e in live_events},
            str(live_events),
        )

        # 3. Transcript loading & session.subagents RPC
        loaded = sub_mod.load_subagent_transcripts(sid, tmp)
        check(
            "load_subagent_transcripts restores persisted steps and metadata",
            len(loaded) == 1
            and loaded[0]["parent_tool_call_id"] == "parent_tc_99"
            and loaded[0]["input_tokens"] == 80
            and loaded[0]["output_tokens"] == 15
            and any(s.get("kind") == "tool" and s.get("tool_name") == "read_file" for s in loaded[0].get("steps", [])),
            str(loaded),
        )

        class _FakeStore:
            def get(self, s):
                return {"id": s, "project_path": tmp} if s == sid else None

        fake_srv = SimpleNamespace(_session_store=_FakeStore(), _norm_project_path=lambda p: os.path.abspath(p))
        rpc_res = handle_session_rpc(SimpleNamespace(srv=fake_srv, params={"session_id": sid}, rid=1), "session.subagents")
        check(
            "session.subagents RPC returns stored runs",
            rpc_res is not None and len(rpc_res["result"]["runs"]) == 1,
            str(rpc_res),
        )
        rpc_missing = handle_session_rpc(SimpleNamespace(srv=fake_srv, params={"session_id": "missing"}, rid=2), "session.subagents")
        check(
            "session.subagents RPC returns empty list for missing session",
            rpc_missing is not None and rpc_missing["result"]["runs"] == [],
            str(rpc_missing),
        )

        # 4. Path-traversal guard and session.subagent.delete RPC
        check(
            "delete_subagent_transcript rejects path traversal ids",
            sub_mod.delete_subagent_transcript(sid, "../evil", tmp) is False
            and sub_mod.delete_subagent_transcript("../bad", loaded[0]["subagent_id"], tmp) is False,
        )
        del_res = handle_session_rpc(
            SimpleNamespace(srv=fake_srv, params={"session_id": sid, "subagent_id": loaded[0]["subagent_id"]}, rid=3),
            "session.subagent.delete",
        )
        after_del = handle_session_rpc(SimpleNamespace(srv=fake_srv, params={"session_id": sid}, rid=4), "session.subagents")
        check(
            "session.subagent.delete removes persisted transcript from disk",
            del_res is not None
            and del_res["result"].get("ok") is True
            and del_res["result"].get("deleted") is True
            and after_del is not None
            and after_del["result"]["runs"] == [],
            f"del={del_res}, after={after_del}",
        )

    finally:
        sub_mod._create_subagent_client = orig_create_client
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_tests()))
