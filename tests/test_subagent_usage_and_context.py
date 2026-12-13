#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""End-to-end verification that subagent LLM calls are billed to UsageTracker/DB
with per-model pricing and that returned subagent reports enter main agent context.

Run: python tests/test_subagent_usage_and_context.py   (exit 0 = pass)
"""
import asyncio
import json
import os
import pathlib
import shutil
import sys
import tempfile
import uuid
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TMP = tempfile.mkdtemp(prefix="pebble_subagent_usage_")
os.environ["PEBBLE_HOME"] = TMP
os.environ["PEBBLE_CONFIG_DIR"] = TMP

import agent_core.agent_chat_history as history  # noqa: E402
from agent_core.agent_chat_service_v2 import (  # noqa: E402
    count_messages_tokens,
    get_agent_chat_service_v2,
    summarize_tool_results,
)
from agent_core.agent_loader import clear_agent_cache  # noqa: E402
from agent_core.chat.tool_cycle import ToolCycle  # noqa: E402
from agent_core.state.tool_runtime import register_usage_sink, unregister_usage_sink  # noqa: E402
from agent_core.tool_executor_impl import AgentToolExecutorImpl  # noqa: E402
from agent_core.tool_impl import subagent as sub_mod  # noqa: E402
import gateway.server as sv  # noqa: E402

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


def write_json(name: str, obj: dict) -> None:
    with open(pathlib.Path(TMP) / name, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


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


def _make_chunk(content=None, tool_calls=None, finish_reason=None, usage=None):
    delta = SimpleNamespace(content=content, reasoning_content=None, tool_calls=tool_calls)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=usage)


def _make_tc_delta(index, tc_id=None, name=None, arguments=None):
    return SimpleNamespace(
        index=index,
        id=tc_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


async def run_tests() -> int:
    orig_create_client = sub_mod._create_subagent_client
    conv_uuid = str(uuid.uuid4())
    try:
        clear_agent_cache()
        write_json(
            "llm_providers.json",
            {
                "activeProviderIndex": 0,
                "providers": [
                    {
                        "id": "prov-main",
                        "provider": "MainVendor",
                        "apiKey": "key-main",
                        "baseUrl": "https://main.example/v1",
                        "models": ["main-pro"],
                    },
                    {
                        "id": "prov-fast",
                        "provider": "FastVendor",
                        "apiKey": "key-fast",
                        "baseUrl": "https://fast.example/v1",
                        "models": ["fast-explore"],
                    },
                ],
            },
        )
        write_json(
            "agent_model_config.json",
            {"version": "1.0", "agents": {"code_agent": {"model_source": "main-pro"}}},
        )
        sv.handle_request(
            "pricing.save",
            {
                "default_currency": "USD",
                "cny_per_usd": 8.0,
                "models": {
                    "main-pro": {
                        "currency": "CNY",
                        "pricing": {"input_per_million": 2.0, "cache_hit_per_million": 0.0, "output_per_million": 8.0},
                    },
                    "fast-explore": {
                        "currency": "USD",
                        "pricing": {"input_per_million": 3.0, "cache_hit_per_million": 0.0, "output_per_million": 15.0},
                    },
                },
            },
            "p1",
        )
        sv.handle_request(
            "model.subagent.set",
            {"agent": "explore", "model": "fast-explore", "providerIndex": 1},
            "m1",
        )

        # Create real conversation & target file
        history.create_agent_conversation("u1", "code_agent", title="usage+ctx test", uuid=conv_uuid)
        with open(os.path.join(TMP, "sample.py"), "w", encoding="utf-8") as f:
            f.write("def demo():\n    return 'hello world'\n")

        # Simulate main agent's own call before delegating to subagent: 1M tokens CNY -> 2.0 CNY = 0.25 USD
        svc = get_agent_chat_service_v2()
        main_usage_obj = SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=0, prompt_cache_hit_tokens=0)
        main_cost = svc._calculate_cost("main-pro", main_usage_obj)
        svc._accumulate_cost(conv_uuid, main_cost, model_name="main-pro")

        emitted_usage = []
        register_usage_sink(conv_uuid, lambda payload: emitted_usage.append(payload))

        round_no = {"n": 0}

        class _FakeCompletions:
            async def create(self, **kwargs):
                round_no["n"] += 1
                if round_no["n"] == 1:
                    return _FakeStream([
                        _make_chunk(
                            tool_calls=[_make_tc_delta(0, tc_id="r1", name="read_file", arguments='{"file_path": "sample.py"}')],
                            finish_reason="tool_calls",
                            usage=SimpleNamespace(prompt_tokens=500_000, completion_tokens=0, prompt_cache_hit_tokens=0),
                        )
                    ])
                return _FakeStream([
                    _make_chunk(
                        content="Summary: `demo` in sample.py:1-2 returns `'hello world'`.",
                        finish_reason="stop",
                        usage=SimpleNamespace(prompt_tokens=500_000, completion_tokens=0, prompt_cache_hit_tokens=0),
                    )
                ])

        class _FakeClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=_FakeCompletions())

            async def close(self):
                return None

        sub_mod._create_subagent_client = lambda cfg, sid="": _FakeClient()

        ex = AgentToolExecutorImpl(project_path=TMP)
        parent_messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "Investigate sample.py"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_sub_1",
                        "type": "function",
                        "function": {"name": "subagent", "arguments": '{"agent":"explore","task":"Read sample.py"}'},
                    }
                ],
            },
        ]
        tokens_before = count_messages_tokens(parent_messages)

        cycle = ToolCycle(
            executor=ex,
            cancel_event=asyncio.Event(),
            execution_order=[],
            order_index=0,
            messages=parent_messages,
            conversation_uuid=conv_uuid,
            agent_name="code_agent",
            project_path=TMP,
            user_message_id=1,
            tool_executions=[],
            pending_todo_events=[],
            llm_config={"api_key": "k", "base_url": "https://main.example/v1", "model": "main-pro"},
            use_model="main-pro",
        )
        async for _ in cycle.run(parent_messages[-1]["tool_calls"]):
            pass

        # 1. Verify DB + UsageTracker stats include BOTH main-pro (0.25 USD) and fast-explore (3.00 USD)
        stats_res = (sv.handle_request("usage.stats", {"range": "session", "session_id": conv_uuid}, "u1") or {}).get("result") or {}
        calls = stats_res.get("calls") or []
        models_in_stats = {row.get("model_name") for row in (stats_res.get("models") or [])}
        check(
            "usage.stats includes main and subagent model costs accurately (3.25 USD total across 3 calls)",
            abs(float(stats_res.get("total_cost", 0.0)) - 3.25) < 1e-4
            and int(stats_res.get("api_calls", 0)) == 3
            and len(calls) == 3
            and {"main-pro", "fast-explore"} <= models_in_stats,
            f"stats={stats_res}",
        )

        # 2. Verify live emitted usage deltas update session totals without clobbering parent model or context ring
        check(
            "live usage sink emitted 2 subagent deltas preserving parent context fields",
            len(emitted_usage) == 2
            and emitted_usage[-1].get("this_call", {}).get("model") == "fast-explore"
            and abs(float(emitted_usage[-1].get("session_cost", 0.0)) - 3.25) < 1e-4
            and "model" not in emitted_usage[-1]
            and "latest_input_tokens" not in emitted_usage[-1]
            and "context_breakdown" not in emitted_usage[-1],
            str(emitted_usage),
        )

        # 3. Verify returned subagent summary entered main agent's messages & context accounting
        tokens_after = count_messages_tokens(parent_messages)
        tool_summary = summarize_tool_results(parent_messages, start=0)
        sub_row = next((r for r in tool_summary if r.get("name") == "subagent"), None)
        tool_msg = next((m for m in parent_messages if m.get("role") == "tool" and m.get("tool_call_id") == "call_sub_1"), None)
        check(
            "subagent returned report is appended to main messages and counted in context breakdown",
            tool_msg is not None
            and "sample.py:1-2" in str(tool_msg.get("content"))
            and tokens_after > tokens_before
            and sub_row is not None
            and sub_row.get("calls") == 1
            and int(sub_row.get("tokens", 0)) > 0,
            f"before={tokens_before}, after={tokens_after}, tool_summary={tool_summary}",
        )

    finally:
        unregister_usage_sink(conv_uuid)
        sub_mod._create_subagent_client = orig_create_client
        shutil.rmtree(TMP, ignore_errors=True)

    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_tests()))
