#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 1 tests for read-only subagent (explore), deny_tools_for_children,
and isolated subagent execution.

Run: python tests/test_subagent_step1.py   (exit 0 = pass)
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent_core.agent_loader import (
    check_agent_tool_policy,
    clear_agent_cache,
    filter_tools_for_agent,
    get_denied_tools_for_child,
    load_agent_yaml,
)
from agent_core.query_state_machine import ToolExecutionContext, ToolUseBlock
from agent_core.state.tool_runtime import request_tool_abort
from agent_core.tool_concurrency import ToolConcurrencyCategory, get_tool_category
from agent_core.tool_definitions import get_tools_definition
from agent_core.tool_executor_impl import AgentToolExecutorImpl
from agent_core.tool_impl import subagent as sub_mod
from agent_core.tool_impl.registry import TOOL_HANDLERS
from agent_core.tool_orchestrator import ToolOrchestrator
from gateway.permission_manager import PermissionManager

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


def _make_chunk(content=None, reasoning=None, tool_calls=None, finish_reason=None, usage=None):
    delta = SimpleNamespace(
        content=content,
        reasoning_content=reasoning,
        tool_calls=tool_calls,
    )
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=usage)


def _make_tc_delta(index, tc_id=None, name=None, arguments=None):
    return SimpleNamespace(
        index=index,
        id=tc_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


async def run_tests() -> int:
    tmp = tempfile.mkdtemp(prefix="pebble-subagent-step1-")
    orig_create_client = sub_mod._create_subagent_client

    try:
        clear_agent_cache()
        explore_def = load_agent_yaml("explore")
        removed_review_def = load_agent_yaml("code_review")
        code_def = load_agent_yaml("code_agent")

        check("explore.yaml loads", explore_def is not None and explore_def.tools.enforce is True)
        check("code_review.yaml removed", removed_review_def is None)
        check(
            "code_agent denies subagent for children",
            code_def is not None and "subagent" in get_denied_tools_for_child("code_agent"),
        )

        all_tools = get_tools_definition()
        denied = get_denied_tools_for_child("code_agent")
        explore_tools = filter_tools_for_agent(all_tools, explore_def, denied_tools=denied)
        explore_names = {t["function"]["name"] for t in explore_tools}
        check(
            "explore schema strictly read-only and omits subagent",
            {"read_file", "grep", "glob", "ls", "git_status", "git_log", "git_diff"} <= explore_names
            and not ({"write_file", "edit_file", "delete_file", "powershell", "execute_code", "subagent"} & explore_names),
            str(sorted(explore_names)),
        )

        # Policy checks: child cannot call write_file or subagent
        check(
            "explore execution policy denies write_file",
            check_agent_tool_policy("explore", "write_file", denied_tools=denied) is not None,
        )
        check(
            "explore execution policy denies subagent",
            check_agent_tool_policy("explore", "subagent", denied_tools=denied) is not None,
        )
        check(
            "subagent is classified READ_ONLY in concurrency and permission manager",
            get_tool_category("subagent") == ToolConcurrencyCategory.READ_ONLY
            and "subagent" in PermissionManager.READONLY_TOOLS,
        )

        ex = AgentToolExecutorImpl(project_path=tmp)
        target_file = os.path.join(tmp, "target.py")
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("def secret_answer():\n    return 42\n")

        # Guardrails: nesting, invalid agent, empty task, cancel
        nested_ctx = ToolExecutionContext(
            conversation_uuid="conv-1",
            agent_name="explore",
            project_path=tmp,
            cancel_event=asyncio.Event(),
            subagent_depth=1,
            denied_tools=("subagent",),
        )
        r_nest = await ex.execute("subagent", {"agent": "explore", "task": "loop"}, nested_ctx)
        check("subagent nesting rejected at executor entry", "Error:" in r_nest and "nesting" in r_nest.lower(), r_nest)

        r_bad_agent = await ex._tool_subagent(agent="unknown_agent", task="hi")
        check("subagent rejects unknown agent", r_bad_agent.startswith("Error: unknown"), r_bad_agent)

        r_removed_review = await ex._tool_subagent(agent="code_review", task="Review diff")
        check("subagent rejects removed code_review", r_removed_review.startswith("Error: unknown"), r_removed_review)

        r_empty_task = await ex._tool_subagent(agent="explore", task="   ")
        check("subagent rejects empty task", r_empty_task.startswith("Error: task is required"), r_empty_task)

        # End-to-end isolated subagent loop with mocked AsyncOpenAI stream
        captured_requests = []
        round_idx = {"n": 0}

        class _FakeCompletions:
            async def create(self, **kwargs):
                captured_requests.append(kwargs)
                round_idx["n"] += 1
                if round_idx["n"] == 1:
                    # Also inject a hallucinated write_file call to verify _sanitize_subagent_tool_calls drops it
                    return _FakeStream([
                        _make_chunk(reasoning="Checking target.py first."),
                        _make_chunk(tool_calls=[
                            _make_tc_delta(0, tc_id="c1", name="read_file", arguments='{"file_path": "target.py"}'),
                            _make_tc_delta(1, tc_id="c2", name="write_file", arguments='{"file_path": "x.py", "content": "bad"}'),
                        ]),
                        _make_chunk(finish_reason="tool_calls"),
                    ])
                return _FakeStream([
                    _make_chunk(
                        content="Summary: `secret_answer` is in target.py:1-2 returning 42.",
                        finish_reason="stop",
                        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=25),
                    )
                ])

        class _FakeClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=_FakeCompletions())

            async def close(self):
                return None

        sub_mod._create_subagent_client = lambda cfg, sid="": _FakeClient()

        emitted_events = []

        async def on_sub_ev(ev):
            emitted_events.append(ev)

        parent_ctx = ToolExecutionContext(
            conversation_uuid="conv-e2e-1",
            agent_name="code_agent",
            project_path=tmp,
            cancel_event=asyncio.Event(),
            parent_llm_config={"api_key": "k", "base_url": "http://localhost:1", "model": "test-model"},
            parent_model="test-model",
            parent_thinking_enabled=False,
            parent_reasoning_effort="low",
            subagent_event_callback=on_sub_ev,
        )

        r_e2e = await TOOL_HANDLERS["subagent"](ex, {
            "agent": "explore",
            "task": "Find secret_answer in target.py",
        }, parent_ctx)

        check(
            "subagent returns concise summary with header",
            r_e2e.startswith("[Subagent: explore | completed | 2 steps |")
            and "secret_answer" in r_e2e
            and "target.py:1-2" in r_e2e,
            r_e2e,
        )
        check(
            "child read_file executed and passed to round 2 LLM request",
            len(captured_requests) == 2
            and any(
                m.get("role") == "tool" and "def secret_answer():" in str(m.get("content"))
                for m in captured_requests[1]["messages"]
            ),
        )
        check(
            "hallucinated write_file was dropped and not executed",
            not os.path.exists(os.path.join(tmp, "x.py")),
        )
        check(
            "subagent emitted start, thinking, tool, text, complete events",
            {e.get("step_type") for e in emitted_events} == {"start", "thinking", "tool", "text", "complete"},
            str([e.get("step_type") for e in emitted_events]),
        )

        # Cancellation propagation
        cancel_ev = asyncio.Event()
        cancel_ev.set()
        cancel_ctx = ToolExecutionContext(
            conversation_uuid="conv-cancel",
            agent_name="code_agent",
            project_path=tmp,
            cancel_event=cancel_ev,
            parent_llm_config={"api_key": "k", "base_url": "http://localhost:1", "model": "test-model"},
            parent_model="test-model",
        )
        r_cancel = await ex._tool_subagent(agent="explore", task="Scan diff", context=cancel_ctx)
        check("subagent respects parent cancel_event", "cancelled" in r_cancel.lower(), r_cancel)

        # Unlimited iterations (> 16 steps) succeed cleanly
        long_round = {"n": 0}

        class _LongCompletions:
            async def create(self, **kwargs):
                long_round["n"] += 1
                idx = long_round["n"]
                if idx <= 20:
                    return _FakeStream([
                        _make_chunk(tool_calls=[
                            _make_tc_delta(
                                0,
                                tc_id=f"long_{idx}",
                                name="glob",
                                arguments=json.dumps({"pattern": f"*.p{idx}"}),
                            )
                        ]),
                        _make_chunk(finish_reason="tool_calls"),
                    ])
                return _FakeStream([
                    _make_chunk(content="Deep exploration report after 20 rounds.", finish_reason="stop")
                ])

        class _LongClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=_LongCompletions())

            async def close(self):
                return None

        sub_mod._create_subagent_client = lambda cfg, sid="": _LongClient()
        long_ctx = ToolExecutionContext(
            conversation_uuid="conv-long",
            agent_name="code_agent",
            project_path=tmp,
            cancel_event=asyncio.Event(),
            parent_llm_config={"api_key": "k", "base_url": "http://localhost:1", "model": "test-model"},
            parent_model="test-model",
        )
        r_long = await ex._tool_subagent(agent="explore", task="Deep exploration", context=long_ctx)
        check(
            "subagent runs beyond 16 iterations cleanly without budget cutoff",
            "[Subagent: explore | completed | 21 steps" in r_long
            and "Deep exploration report after 20 rounds." in r_long,
            r_long,
        )

        # Identical-tool stall guard triggers a tool-free final wrap-up
        stall_requests = []

        class _StallCompletions:
            async def create(self, **kwargs):
                stall_requests.append(kwargs)
                if len(stall_requests) <= 3:
                    return _FakeStream([
                        _make_chunk(tool_calls=[
                            _make_tc_delta(
                                0,
                                tc_id=f"rep_{len(stall_requests)}",
                                name="read_file",
                                arguments='{"file_path": "target.py"}',
                            )
                        ]),
                        _make_chunk(finish_reason="tool_calls"),
                    ])
                return _FakeStream([
                    _make_chunk(content="Wrapped-up report from collected target.py findings.", finish_reason="stop")
                ])

        class _StallClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=_StallCompletions())

            async def close(self):
                return None

        sub_mod._create_subagent_client = lambda cfg, sid="": _StallClient()
        r_stall = await ex._tool_subagent(agent="explore", task="Check stall guard", context=long_ctx)
        check(
            "identical loop guard forces tool-free summary without losing findings",
            len(stall_requests) == 4
            and "tools" not in stall_requests[3]
            and "[Subagent: explore | completed | 4 steps" in r_stall
            and "Wrapped-up report from collected target.py findings." in r_stall,
            f"reqs={len(stall_requests)}, res={r_stall}",
        )

        # Manual per-subagent abort via request_tool_abort interrupts immediately without cancelling parent
        abort_events = []

        class _SlowCompletions:
            async def create(self, **kwargs):
                await asyncio.sleep(30.0)
                return _FakeStream([_make_chunk(content="never reached", finish_reason="stop")])

        class _SlowClient:
            def __init__(self):
                self.chat = SimpleNamespace(completions=_SlowCompletions())

            async def close(self):
                return None

        sub_mod._create_subagent_client = lambda cfg, sid="": _SlowClient()
        parent_unstopped = asyncio.Event()

        async def on_abort_ev(ev):
            abort_events.append(ev)

        abort_ctx = ToolExecutionContext(
            conversation_uuid="conv-abort",
            agent_name="code_agent",
            project_path=tmp,
            cancel_event=parent_unstopped,
            parent_llm_config={"api_key": "k", "base_url": "http://localhost:1", "model": "test-model"},
            parent_model="test-model",
            subagent_event_callback=on_abort_ev,
        )
        orch = ToolOrchestrator(tool_executor=ex, max_concurrency=2)
        abort_block = ToolUseBlock(
            id="tc_abort_sub_1",
            name="subagent",
            arguments={"agent": "explore", "task": "Slow scan"},
        )

        async def _trigger_abort():
            await asyncio.sleep(0.1)
            assert request_tool_abort("tc_abort_sub_1")

        t0 = asyncio.get_running_loop().time()
        trigger_task = asyncio.create_task(_trigger_abort())
        orch_updates = []
        async for upd in orch.run_tools([abort_block], abort_ctx):
            orch_updates.append(upd)
        await trigger_task
        elapsed_abort = asyncio.get_running_loop().time() - t0
        final_res = next((u.result for u in orch_updates if u.result is not None), None)
        complete_ev = next((e for e in abort_events if e.get("step_type") == "complete"), None)
        check(
            "manual tool abort stops subagent immediately (< 2s) and reports cancellation in English",
            elapsed_abort < 2.0
            and not parent_unstopped.is_set()
            and final_res is not None
            and final_res.status == "cancelled"
            and final_res.output.startswith("[Interrupted by user]")
            and "manually cancelled" in final_res.output.lower()
            and complete_ev is not None
            and complete_ev.get("status") == "cancelled",
            f"elapsed={elapsed_abort:.2f}s, status={getattr(final_res, 'status', None)}, out={getattr(final_res, 'output', None)}",
        )

    finally:
        sub_mod._create_subagent_client = orig_create_client
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_tests()))
