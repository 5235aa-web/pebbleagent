#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 1 tests for subagent model selection RPCs and independent thinking resolution.

Run: python tests/test_subagent_model_config.py   (exit 0 = pass)
"""
import asyncio
import json
import os
import pathlib
import shutil
import sys
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TMP = tempfile.mkdtemp(prefix="pebble_subagent_model_")
os.environ["PEBBLE_HOME"] = TMP
os.environ["PEBBLE_CONFIG_DIR"] = TMP

import gateway.server as srv  # noqa: E402
from agent_core.agent_chat_service_v2 import get_agent_chat_service_v2  # noqa: E402
from agent_core.agent_loader import clear_agent_cache  # noqa: E402
from agent_core.query_state_machine import ToolExecutionContext  # noqa: E402
from agent_core.tool_executor_impl import AgentToolExecutorImpl  # noqa: E402
from agent_core.tool_impl import subagent as sub_mod  # noqa: E402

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


def read_json(name: str) -> dict:
    with open(pathlib.Path(TMP) / name, "r", encoding="utf-8") as f:
        return json.load(f)


def call(method: str, params=None, rid: str = "t") -> dict:
    return srv.handle_request(method, params or {}, rid) or {}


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


def _make_stop_chunk(text: str):
    delta = SimpleNamespace(content=text, reasoning_content=None, tool_calls=None)
    choice = SimpleNamespace(delta=delta, finish_reason="stop")
    return SimpleNamespace(choices=[choice], usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))


async def run_tests() -> int:
    orig_create_client = sub_mod._create_subagent_client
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
                        "models": ["main-pro", "shared-model"],
                        "thinking_enabled": True,
                        "reasoning_effort": "high",
                    },
                    {
                        "id": "prov-fast",
                        "provider": "FastVendor",
                        "apiKey": "key-fast",
                        "baseUrl": "https://fast.example/v1",
                        "models": ["fast-explore", "shared-model"],
                        "thinking_enabled": True,
                        "reasoning_effort": "medium",
                        "model_thinking": {
                            "fast-explore": {
                                "thinking_enabled": False,
                                "reasoning_effort": "low",
                            }
                        },
                    },
                    {
                        "id": "prov-unready",
                        "provider": "UnreadyVendor",
                        "apiKey": "",
                        "baseUrl": "",
                        "models": ["broken-model"],
                    },
                ],
            },
        )
        write_json(
            "agent_model_config.json",
            {
                "version": "1.0",
                "agents": {
                    "code_agent": {
                        "model_source": "main-pro",
                        "custom_model": None,
                        "temperature": None,
                        "max_tokens": 999,
                    }
                },
            },
        )

        # 1. Default snapshot
        opts0 = call("model.options")["result"]
        sub0 = opts0.get("subagentModels") or {}
        check(
            "model.options defaults explore to inherit and omits code_review",
            sub0.get("explore", {}).get("mode") == "inherit"
            and sub0.get("explore", {}).get("ready") is True
            and "code_review" not in sub0,
            str(sub0),
        )

        # 2. Set explore to fast-explore on secondary provider without mutating activeProviderIndex or code_agent
        res_set = call(
            "model.subagent.set",
            {"agent": "explore", "model": "fast-explore", "providerIndex": 1},
        )["result"]
        prov_after = read_json("llm_providers.json")
        agent_after = read_json("agent_model_config.json")
        explore_snap = (res_set.get("subagentModels") or {}).get("explore") or {}
        check(
            "model.subagent.set updates explore only and keeps activeProviderIndex and code_agent",
            res_set.get("ok") is True
            and prov_after.get("activeProviderIndex") == 0
            and agent_after["agents"]["code_agent"]["model_source"] == "main-pro"
            and explore_snap.get("mode") == "custom"
            and explore_snap.get("model") == "fast-explore"
            and explore_snap.get("providerId") == "prov-fast"
            and explore_snap.get("providerName") == "FastVendor",
            f"res={res_set}, active={prov_after.get('activeProviderIndex')}",
        )

        # 3. Duplicate model ID disambiguation via providerId
        res_dup = call(
            "model.subagent.set",
            {"agent": "explore", "model": "shared-model", "providerIndex": 1},
        )["result"]
        svc = get_agent_chat_service_v2()
        explore_cfg = svc._get_llm_config("explore")
        check(
            "duplicate model id resolves to bound providerId rather than activeProviderIndex",
            res_dup.get("ok") is True
            and explore_cfg.get("model") == "shared-model"
            and explore_cfg.get("base_url") == "https://fast.example/v1"
            and explore_cfg.get("api_key") == "key-fast",
            str(explore_cfg),
        )

        # Restore explore to fast-explore before step 4
        call("model.subagent.set", {"agent": "explore", "model": "fast-explore", "providerIndex": 1})

        # 4. Subagent runtime uses independent provider & model_thinking when overridden
        seen_calls = []

        class _FakeCompletions:
            async def create(self, **kwargs):
                seen_calls.append({"request": kwargs})
                return _FakeStream([_make_stop_chunk("ok")])

        class _FakeClient:
            def __init__(self, cfg):
                self._cfg = cfg
                self.chat = SimpleNamespace(completions=_FakeCompletions())

            async def close(self):
                return None

        seen_cfgs = []

        def _fake_create_client(cfg, sid=""):
            seen_cfgs.append(dict(cfg))
            return _FakeClient(cfg)

        sub_mod._create_subagent_client = _fake_create_client

        ex = AgentToolExecutorImpl(project_path=TMP)
        parent_ctx = ToolExecutionContext(
            conversation_uuid="conv-model-test",
            agent_name="code_agent",
            project_path=TMP,
            cancel_event=asyncio.Event(),
            parent_llm_config={
                "api_key": "key-main",
                "base_url": "https://main.example/v1",
                "model": "main-pro",
            },
            parent_model="main-pro",
            parent_thinking_enabled=True,
            parent_reasoning_effort="high",
        )

        r_custom = await ex._tool_subagent(agent="explore", task="Inspect repo", context=parent_ctx)
        check(
            "overridden explore subagent hits FastVendor and uses fast-explore thinking=disabled",
            "[Subagent: explore | completed" in r_custom
            and len(seen_cfgs) == 1
            and seen_cfgs[0].get("base_url") == "https://fast.example/v1"
            and seen_cfgs[0].get("model") == "fast-explore"
            and seen_calls[0]["request"].get("model") == "fast-explore"
            and seen_calls[0]["request"].get("extra_body") == {"thinking": {"type": "disabled"}},
            f"cfgs={seen_cfgs}, req={seen_calls[0]['request'] if seen_calls else None}",
        )

        # 5. Reset all back to inherit and verify parent model/thinking are reused
        res_reset = call("model.subagent.set", {"agent": "all", "model": "inherit"})["result"]
        opts1 = call("model.options")["result"]["subagentModels"]
        check(
            "reset all restores inherit for explore subagent",
            res_reset.get("ok") is True
            and opts1.get("explore", {}).get("mode") == "inherit",
            str(opts1),
        )

        seen_cfgs.clear()
        seen_calls.clear()
        r_inherit = await ex._tool_subagent(agent="explore", task="Inspect repo again", context=parent_ctx)
        check(
            "inherited explore subagent reuses parent llm_config and parent thinking",
            "[Subagent: explore | completed" in r_inherit
            and len(seen_cfgs) == 1
            and seen_cfgs[0].get("base_url") == "https://main.example/v1"
            and seen_cfgs[0].get("model") == "main-pro"
            and seen_calls[0]["request"].get("reasoning_effort") == "high"
            and seen_calls[0]["request"].get("extra_body") == {"thinking": {"type": "enabled"}},
            f"cfgs={seen_cfgs}, req={seen_calls[0]['request'] if seen_calls else None}",
        )

        # 6. Validation guards
        bad_agent = call("model.subagent.set", {"agent": "code_agent", "model": "main-pro"})["result"]
        bad_review = call("model.subagent.set", {"agent": "code_review", "model": "main-pro"})["result"]
        bad_unready = call("model.subagent.set", {"agent": "explore", "model": "broken-model"})["result"]
        bad_missing = call("model.subagent.set", {"agent": "explore", "model": "non-existent"})["result"]
        check(
            "validation rejects non-subagent, removed code_review, unready provider model, and unknown model",
            bad_agent.get("ok") is False
            and bad_review.get("ok") is False
            and bad_unready.get("ok") is False
            and bad_missing.get("ok") is False,
            f"{bad_agent} / {bad_review} / {bad_unready} / {bad_missing}",
        )

    finally:
        sub_mod._create_subagent_client = orig_create_client
        shutil.rmtree(TMP, ignore_errors=True)

    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_tests()))
