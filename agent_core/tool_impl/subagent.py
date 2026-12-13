"""Read-only subagent delegation tool (isolated context execution)."""

import asyncio
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional

from openai import AsyncOpenAI

from ..agent_loader import (
    filter_tools_for_agent,
    get_agent_prompt_parts,
    get_cached_agent,
    get_denied_tools_for_child,
)
from .. import agent_chat_history as history
from ..chat.prompt import compose_system_prompt
from ..chat.stream_client import StreamConsumer, open_stream
from ..chat.tool_cycle import ToolCycle
from ..llm_client import apply_reasoning_mode, build_default_headers, keep_max_effort
from ..query_state_machine import ToolExecutionContext, ToolUseBlock
from ..safe_json import ensure_valid_json_arguments, safe_json_loads
from ..state.tool_runtime import emit_subagent_event as _emit_runtime_subagent_event, emit_usage_event as _emit_runtime_usage_event, is_tool_aborted
from ..tool_concurrency import get_max_concurrency
from ..tool_definitions import get_tools_definition
from ..tool_orchestrator import ToolOrchestrator

logger = logging.getLogger(__name__)

ALLOWED_SUBAGENTS = frozenset({"explore", "code_review"})
STALL_REPEAT_THRESHOLD = 3


def _build_subagent_stream_params(
    use_model: str,
    messages: List[Dict[str, Any]],
    temperature: Any,
    top_p: Any,
    thinking_enabled: bool,
    reasoning_effort: str,
    llm_config: Dict[str, Any],
    tools: Optional[List[Dict[str, Any]]] = None,
    is_deepseek: bool = False,
) -> Dict[str, Any]:
    """Build Chat Completions stream request parameters for a subagent round."""
    from ..agent_chat_service_v2 import build_thinking_params

    stream_params: Dict[str, Any] = {
        "model": use_model,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "top_p": top_p,
    }
    stream_params.update(
        build_thinking_params(
            use_model,
            thinking_enabled,
            reasoning_effort,
            keep_max_effort(llm_config),
        )
    )
    apply_reasoning_mode(stream_params, llm_config)
    if tools:
        stream_params["tools"] = tools
        if not (is_deepseek and thinking_enabled):
            stream_params["tool_choice"] = "auto"

    if is_deepseek and thinking_enabled and tools:
        stream_params["messages"] = [
            {**m, "reasoning_content": ""}
            if m.get("role") == "assistant" and m.get("reasoning_content") is None
            else m
            for m in messages
        ]
    return stream_params


def _record_subagent_usage(conv_uuid: str, use_model: str, usage: Any) -> None:
    """Bill a subagent LLM call into UsageTracker/DB and emit a session-level usage delta."""
    if not usage or not conv_uuid:
        return
    try:
        from ..agent_chat_service_v2 import get_agent_chat_service_v2
        from ..chat.usage import convert_currency, normalize_currency, resolve_cny_per_usd

        svc = get_agent_chat_service_v2()
        tracker = svc._ensure_usage()
        cost_info = svc._calculate_cost(use_model, usage)
        if cost_info is None:
            cost_info = svc._unpriced_cost_info(usage)
            cost_info["currency"] = normalize_currency(tracker.pricing.get("default_currency"), "CNY")

        session_usage = svc._accumulate_cost(conv_uuid, cost_info, model_name=use_model)
        rate = resolve_cny_per_usd(tracker.pricing)
        sess_cur = normalize_currency(session_usage.get("currency"), "CNY")
        sess_cost = float(session_usage.get("total_cost", 0.0) or 0.0)
        # Omit `model`, `latest_input_tokens`, `model_context_limit`, and
        # `context_breakdown` so subagent calls update session billing without
        # overwriting the main agent's active model badge or context ring.
        _emit_runtime_usage_event(conv_uuid, {
            "session_cost": round(sess_cost, 6),
            "session_currency": sess_cur,
            "session_cost_cny": round(convert_currency(sess_cost, sess_cur, "CNY", rate), 6),
            "cny_per_usd": rate,
            "session_input_tokens": int(session_usage.get("total_input_tokens", 0) or 0),
            "session_output_tokens": int(session_usage.get("total_output_tokens", 0) or 0),
            "session_cache_hit_tokens": int(session_usage.get("total_cache_hit_tokens", 0) or 0),
            "period": cost_info.get("period"),
            "this_call": {**cost_info, "model": use_model},
        })
    except Exception as e:
        logger.debug(f"[Subagent] Failed to record usage for {use_model}: {e}")


def _tool_batch_signature(tool_calls: List[Dict[str, Any]]) -> tuple:
    """Normalized signature of a tool-call round to detect identical infinite loops."""
    sig = []
    for tc in tool_calls:
        fn = tc.get("function") or {}
        name = str(fn.get("name") or "")
        raw_args = fn.get("arguments") or "{}"
        parsed = safe_json_loads(raw_args, default=raw_args)
        try:
            norm_args = json.dumps(parsed, sort_keys=True, ensure_ascii=False)
        except Exception:
            norm_args = str(raw_args)
        sig.append((name, norm_args))
    return tuple(sig)


def _create_subagent_client(llm_config: Dict[str, Any], session_id: str = "") -> AsyncOpenAI:
    """Create an AsyncOpenAI client for a subagent run."""
    return AsyncOpenAI(
        api_key=llm_config.get("api_key") or os.getenv("OPENAI_API_KEY", "local-dev-key"),
        base_url=llm_config.get("base_url") or os.getenv("OPENAI_BASE_URL", "http://localhost:8080/v1"),
        timeout=300.0,
        default_headers=build_default_headers(llm_config, session_id),
    )


def _resolve_subagent_llm(
    agent_name: str,
    agent_def: Any,
    context: Optional[ToolExecutionContext],
) -> Dict[str, Any]:
    """Resolve model & provider config for a subagent.

    Prefers explicit per-agent config in agent_model_config.json or agent YAML;
    when configured as `inherit`, reuses the parent turn's active llm_config.
    """
    from ..agent_chat_service_v2 import _read_json_config, get_agent_chat_service_v2

    model_cfg = _read_json_config("agent_model_config.json") or {}
    agent_override = (model_cfg.get("agents") or {}).get(agent_name) or {}
    override_source = str(agent_override.get("model_source") or "inherit").strip()
    yaml_model = str(getattr(agent_def, "model", "inherit") or "inherit").strip()

    has_explicit_override = (override_source and override_source != "inherit") or (
        yaml_model and yaml_model != "inherit"
    )
    if not has_explicit_override and context and context.parent_llm_config:
        cfg = dict(context.parent_llm_config)
        if context.parent_model:
            cfg["model"] = context.parent_model
        cfg["_inherited"] = True
        return cfg

    cfg = dict(get_agent_chat_service_v2()._get_llm_config(agent_name))
    cfg["_inherited"] = not has_explicit_override
    return cfg


def _sanitize_subagent_tool_calls(
    tool_calls_chunks: Dict[int, dict], tools: List[Dict[str, Any]]
) -> Optional[List[Dict[str, Any]]]:
    """Normalize streamed tool calls against the subagent's allowed tool schemas."""
    if not tool_calls_chunks:
        return None
    raw_calls = [tool_calls_chunks[idx] for idx in sorted(tool_calls_chunks.keys())]
    valid_names: Dict[str, str] = {}
    for tool_def in tools:
        tname = (tool_def.get("function") or {}).get("name", "")
        if tname and tname != "_unknown_tool":
            valid_names[tname] = tname
            valid_names[tname.lower()] = tname

    cleaned: List[Dict[str, Any]] = []
    for tc in raw_calls:
        func = tc.get("function") if isinstance(tc.get("function"), dict) else {}
        raw_name = str(func.get("name") or "").strip()
        if not raw_name:
            continue
        canonical = valid_names.get(raw_name) or valid_names.get(raw_name.lower())
        if not canonical:
            logger.warning(f"[Subagent] Dropping disallowed/unknown tool call: {raw_name}")
            continue
        tc_id = tc.get("id") or f"call_{uuid.uuid4().hex[:16]}"
        norm_args = ensure_valid_json_arguments(func.get("arguments"))
        cleaned.append({
            "id": tc_id,
            "type": "function",
            "function": {"name": canonical, "arguments": norm_args},
        })
    return cleaned or None


async def _emit_subagent_event(
    context: Optional[ToolExecutionContext], payload: Dict[str, Any]
) -> None:
    """Safely emit a subagent event to context callback and session runtime sink."""
    cb = getattr(context, "subagent_event_callback", None) if context else None
    if cb is not None:
        try:
            res = cb(payload)
            if asyncio.iscoroutine(res):
                await res
        except Exception as e:
            logger.debug(f"[Subagent] Event callback ignored error: {e}")
    conv_uuid = getattr(context, "conversation_uuid", None) if context else None
    if conv_uuid:
        _emit_runtime_subagent_event(conv_uuid, payload)


def _clip_step_text(text: str, limit: int = 4000) -> str:
    if not text or len(text) <= limit:
        return text
    return text[:limit] + f"\n...(truncated, {len(text)} chars total)"


def _record_subagent_transcript(
    conversation_uuid: str,
    project_path: str,
    subagent_id: str,
    parent_tool_call_id: str,
    agent_name: str,
    model: str,
    task: str,
    status: str,
    duration_s: float,
    iterations: int,
    input_tokens: int,
    output_tokens: int,
    summary: str,
    steps: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Best-effort transcript write into subagents/ directory."""
    if not conversation_uuid:
        return
    try:
        from ..transcript_manager import get_agent_transcript_path
        path = get_agent_transcript_path(
            session_id=conversation_uuid,
            agent_id=subagent_id,
            project_path=project_path,
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        entry = {
            "subagent_id": subagent_id,
            "parent_tool_call_id": parent_tool_call_id,
            "agent": agent_name,
            "model": model,
            "task": task,
            "status": status,
            "iterations": iterations,
            "duration_s": round(duration_s, 3),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "summary": summary,
            "steps": steps or [],
            "timestamp": time.time(),
        }
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.debug(f"[Subagent] Failed to write transcript: {e}")


def load_subagent_transcripts(
    session_id: str, project_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Load persisted subagent runs for a session in chronological order."""
    if not session_id:
        return []
    try:
        from ..transcript_manager import get_project_dir
        proj_dir = get_project_dir(project_path or os.getcwd())
        sub_dir = os.path.join(proj_dir, session_id, "subagents")
        if not os.path.isdir(sub_dir):
            return []
        runs: List[Dict[str, Any]] = []
        for fname in sorted(os.listdir(sub_dir)):
            if not fname.endswith(".jsonl"):
                continue
            fpath = os.path.join(sub_dir, fname)
            if not os.path.isfile(fpath):
                continue
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict) and obj.get("subagent_id"):
                            runs.append(obj)
                    except Exception:
                        continue
        runs.sort(key=lambda r: float(r.get("timestamp") or 0))
        return runs
    except Exception as e:
        logger.debug(f"[Subagent] Failed to load transcripts: {e}")
        return []


def delete_subagent_transcript(
    session_id: str, subagent_id: str, project_path: Optional[str] = None
) -> bool:
    """Delete persisted subagent transcript record(s) for a single run."""
    sid = str(session_id or "").strip()
    aid = str(subagent_id or "").strip()
    if not sid or not aid:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", sid) or not re.fullmatch(r"[A-Za-z0-9_.-]+", aid):
        return False
    try:
        from ..transcript_manager import get_agent_transcript_path, get_project_dir

        proj_dir = get_project_dir(project_path or os.getcwd())
        sub_dir = os.path.realpath(os.path.join(proj_dir, sid, "subagents"))
        if not os.path.isdir(sub_dir):
            return False

        removed = False
        direct_path = os.path.realpath(
            get_agent_transcript_path(session_id=sid, agent_id=aid, project_path=project_path)
        )
        if direct_path.startswith(sub_dir + os.sep) and os.path.isfile(direct_path):
            os.remove(direct_path)
            removed = True

        # Clean up any matching lines in remaining .jsonl files under subagents/.
        for fname in sorted(os.listdir(sub_dir)):
            if not fname.endswith(".jsonl"):
                continue
            fpath = os.path.realpath(os.path.join(sub_dir, fname))
            if not fpath.startswith(sub_dir + os.sep) or not os.path.isfile(fpath):
                continue
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            kept: List[str] = []
            matched_here = False
            for line in lines:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except Exception:
                    kept.append(line)
                    continue
                if isinstance(obj, dict) and str(obj.get("subagent_id") or "") == aid:
                    matched_here = True
                    continue
                kept.append(line)
            if not matched_here:
                continue
            removed = True
            if kept:
                with open(fpath, "w", encoding="utf-8") as f:
                    f.writelines(kept)
            else:
                os.remove(fpath)
        return removed
    except Exception as e:
        logger.debug(f"[Subagent] Failed to delete transcript {aid}: {e}")
        return False


class SubagentToolsMixin:
    """Provides isolated read-only subagent delegation."""

    async def _tool_subagent(
        self,
        agent: str = "explore",
        task: str = "",
        context: Optional[ToolExecutionContext] = None,
    ) -> str:
        """Delegate a self-contained read-only investigation or review to a subagent."""
        if context is not None and getattr(context, "subagent_depth", 0) >= 1:
            return "Error: Subagent nesting is not allowed (max depth = 1)."

        agent_name = (agent or "").strip()
        if not agent_name:
            return f"Error: agent is required. Valid subagents: {', '.join(sorted(ALLOWED_SUBAGENTS))}"
        if agent_name not in ALLOWED_SUBAGENTS:
            return (
                f"Error: unknown or disallowed subagent '{agent_name}'. "
                f"Valid subagents: {', '.join(sorted(ALLOWED_SUBAGENTS))}"
            )

        task_text = (task or "").strip()
        if not task_text:
            return "Error: task is required. Describe what the subagent should investigate or review."

        agent_def = get_cached_agent(agent_name)
        if agent_def is None:
            return f"Error: Subagent configuration not found: {agent_name}"

        project_path = (
            (context.project_path if context and context.project_path else None)
            or getattr(self, "_current_project_path", "")
            or os.getcwd()
        )
        parent_cancel_event = context.cancel_event if context and context.cancel_event else None
        sub_cancel_event = asyncio.Event()
        cancel_reason: Dict[str, Optional[str]] = {"kind": None}
        parent_agent = context.agent_name if context else ""
        conv_uuid = context.conversation_uuid if context else ""
        # Capture before any await so concurrent subagent calls keep distinct parent ids.
        parent_tool_call_id = (
            getattr(context, "current_tool_id", None)
            or getattr(context, "snapshot_tool_call_id", None)
            or ""
        ) if context else ""

        def _check_cancel_kind() -> Optional[str]:
            if parent_cancel_event is not None and parent_cancel_event.is_set():
                return "parent"
            if parent_tool_call_id and is_tool_aborted(parent_tool_call_id):
                return "user_abort"
            return None
        subagent_id = f"{agent_name}_{uuid.uuid4().hex[:8]}"

        llm_config = _resolve_subagent_llm(agent_name, agent_def, context)
        use_model = str(llm_config.get("model") or "gpt-4")
        temperature = (
            agent_def.temperature
            if agent_def.temperature is not None
            else llm_config.get("temperature", 0.3)
        )
        top_p = llm_config.get("top_p")
        is_inherited = bool(llm_config.get("_inherited", True))
        if not is_inherited:
            cfg_thinking = llm_config.get("thinking_enabled")
            thinking_enabled = cfg_thinking if cfg_thinking is not None else True
            reasoning_effort = str(llm_config.get("reasoning_effort") or "").strip() or "high"
        else:
            thinking_enabled = (
                context.parent_thinking_enabled
                if context and context.parent_thinking_enabled is not None
                else True
            )
            reasoning_effort = (
                context.parent_reasoning_effort
                if context and context.parent_reasoning_effort
                else "medium"
            )
        is_deepseek = "deepseek" in use_model.lower()

        denied_tools = tuple(sorted(get_denied_tools_for_child(parent_agent)))
        tools = filter_tools_for_agent(
            get_tools_definition(), agent_def, denied_tools=denied_tools
        )

        own_prompt, skills_prompt = get_agent_prompt_parts(agent_def)
        system_prompt = compose_system_prompt(own_prompt + skills_prompt, "", project_path, "")

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task_text},
        ]

        start_ts = time.monotonic()
        base_ev = {
            "type": "subagent_event",
            "subagent_id": subagent_id,
            "parent_tool_call_id": parent_tool_call_id,
            "session_id": conv_uuid,
            "agent": agent_name,
        }
        await _emit_subagent_event(context, {
            **base_ev,
            "task": task_text,
            "status": "running",
            "step_type": "start",
            "model": use_model,
        })

        client = _create_subagent_client(llm_config, conv_uuid)
        orchestrator = ToolOrchestrator(
            tool_executor=self,
            max_concurrency=get_max_concurrency(),
        )

        iterations = 0
        final_text = ""
        all_text = ""
        total_input_tokens = 0
        total_output_tokens = 0
        steps_log: List[Dict[str, Any]] = []
        status = "completed"
        last_tool_sig: Optional[tuple] = None
        repeat_tool_rounds = 0
        loop_task: Optional[asyncio.Task] = None
        watch_task: Optional[asyncio.Task] = None

        async def _execute_subagent_loop() -> None:
            nonlocal iterations, final_text, all_text, total_input_tokens, total_output_tokens
            nonlocal status, last_tool_sig, repeat_tool_rounds

            while True:
                kind = _check_cancel_kind()
                if kind or sub_cancel_event.is_set():
                    cancel_reason["kind"] = cancel_reason["kind"] or kind or "parent"
                    sub_cancel_event.set()
                    status = "cancelled"
                    final_text = final_text or "Subagent cancelled by user."
                    break

                iterations += 1

                # Keep prior tool messages compact inside the child loop.
                for m in messages:
                    if m.get("role") == "tool" and isinstance(m.get("content"), str):
                        m["content"] = history._truncate_context_text(
                            m["content"], history.MAX_TOOL_OUTPUT_CONTEXT_CHARS
                        )

                stream_params = _build_subagent_stream_params(
                    use_model=use_model,
                    messages=messages,
                    temperature=temperature,
                    top_p=top_p,
                    thinking_enabled=thinking_enabled,
                    reasoning_effort=reasoning_effort,
                    llm_config=llm_config,
                    tools=tools,
                    is_deepseek=is_deepseek,
                )

                stream, open_status, graceful_abort = await open_stream(
                    client, stream_params, sub_cancel_event
                )
                if open_status == "cancelled":
                    status = "cancelled"
                    final_text = final_text or "Subagent cancelled by user."
                    break
                if stream is None:
                    if graceful_abort:
                        break
                    status = "failed"
                    final_text = "Error: Subagent failed to open LLM stream."
                    break

                local_order: List[dict] = []
                consumer = StreamConsumer(local_order, 0, sub_cancel_event)
                async for ev in consumer.consume(stream):
                    ev_type = ev.get("type")
                    if ev_type in ("content", "reasoning") and ev.get("content"):
                        await _emit_subagent_event(context, {
                            **base_ev,
                            "status": "running",
                            "step_type": "thinking" if ev_type == "reasoning" else "text",
                            "content": ev["content"],
                            "iteration": iterations,
                        })

                if consumer.reasoning:
                    steps_log.append({
                        "kind": "thinking",
                        "content": _clip_step_text(consumer.reasoning),
                        "iteration": iterations,
                    })
                if consumer.content:
                    steps_log.append({
                        "kind": "text",
                        "content": _clip_step_text(consumer.content),
                        "iteration": iterations,
                    })

                if consumer.usage:
                    total_input_tokens += int(getattr(consumer.usage, "prompt_tokens", 0) or 0)
                    total_output_tokens += int(getattr(consumer.usage, "completion_tokens", 0) or 0)
                    _record_subagent_usage(conv_uuid, use_model, consumer.usage)

                if consumer.content:
                    all_text = consumer.content if not all_text else f"{all_text}\n\n{consumer.content}"
                    final_text = consumer.content

                if consumer.interrupted or sub_cancel_event.is_set():
                    status = "cancelled"
                    final_text = final_text or "Subagent cancelled by user."
                    break

                tool_calls = _sanitize_subagent_tool_calls(consumer.tool_calls_chunks, tools)
                if not tool_calls:
                    break

                messages.append({
                    "role": "assistant",
                    "content": consumer.content or None,
                    "tool_calls": tool_calls,
                    "reasoning_content": consumer.reasoning or None,
                })

                blocks: List[ToolUseBlock] = []
                for tc in tool_calls:
                    raw_args = (tc.get("function") or {}).get("arguments", "{}")
                    parsed_args = safe_json_loads(raw_args, default={})
                    blocks.append(ToolUseBlock(
                        id=tc["id"],
                        name=tc["function"]["name"],
                        arguments=parsed_args if isinstance(parsed_args, dict) else {},
                    ))

                child_ctx = ToolExecutionContext(
                    conversation_uuid=conv_uuid,
                    agent_name=agent_name,
                    project_path=project_path,
                    cancel_event=sub_cancel_event,
                    subagent_depth=(context.subagent_depth + 1) if context else 1,
                    denied_tools=denied_tools,
                    parent_llm_config=llm_config,
                    parent_model=use_model,
                    parent_thinking_enabled=thinking_enabled,
                    parent_reasoning_effort=reasoning_effort,
                )

                results_map: Dict[str, Any] = {}
                async for update in orchestrator.run_tools(blocks, child_ctx):
                    ev = update.event
                    res = update.result
                    tc_id = res.tool_call_id if res else ev.tool_execution_id
                    await _emit_subagent_event(context, {
                        **base_ev,
                        "status": "running",
                        "step_type": "tool",
                        "tool_call_id": tc_id,
                        "tool_name": ev.tool_name,
                        "tool_status": ev.status,
                        "input": ev.input or "",
                        "output": ev.output or "",
                        "duration": ev.duration or 0,
                        "iteration": iterations,
                    })
                    if res is not None:
                        results_map[res.tool_call_id] = res
                        steps_log.append({
                            "kind": "tool",
                            "tool_call_id": res.tool_call_id,
                            "tool_name": res.tool_name,
                            "tool_status": res.status,
                            "input": _clip_step_text(res.input or "", 1000),
                            "output": _clip_step_text(res.output or "", 4000),
                            "duration": res.duration,
                            "iteration": iterations,
                        })
                    elif ev.status == "cancelled":
                        steps_log.append({
                            "kind": "tool",
                            "tool_call_id": tc_id,
                            "tool_name": ev.tool_name,
                            "tool_status": "cancelled",
                            "input": _clip_step_text(ev.input or "", 1000),
                            "output": "Cancelled by user",
                            "duration": ev.duration or 0,
                            "iteration": iterations,
                        })
                    if sub_cancel_event.is_set() or _check_cancel_kind():
                        status = "cancelled"
                        break

                for tc in tool_calls:
                    tc_id = tc["id"]
                    res = results_map.get(tc_id)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "content": res.output if res else "Error: Tool execution result not found",
                    })

                if child_ctx.pending_images:
                    # Reuse ToolCycle helper on a temporary holder for visual read_file images.
                    holder = ToolCycle(
                        executor=self,
                        cancel_event=sub_cancel_event,
                        execution_order=[],
                        order_index=0,
                        messages=messages,
                        conversation_uuid=conv_uuid,
                        agent_name=agent_name,
                        project_path=project_path,
                        user_message_id=0,
                        tool_executions=[],
                        pending_todo_events=[],
                    )
                    holder._inject_pending_images(child_ctx.pending_images)

                if status == "cancelled":
                    break

                batch_sig = _tool_batch_signature(tool_calls)
                if batch_sig == last_tool_sig:
                    repeat_tool_rounds += 1
                else:
                    last_tool_sig = batch_sig
                    repeat_tool_rounds = 1

                if repeat_tool_rounds >= STALL_REPEAT_THRESHOLD and not sub_cancel_event.is_set():
                    # Guard against infinite identical loops while still forcing a
                    # tool-free final wrap-up so prior observations are never lost.
                    iterations += 1
                    messages.append({
                        "role": "user",
                        "content": (
                            "You have repeated identical tool calls multiple rounds without new progress. "
                            "Stop calling tools and immediately produce your structured final report "
                            "strictly from the verified tool outputs already collected above."
                        ),
                    })
                    summary_params = _build_subagent_stream_params(
                        use_model=use_model,
                        messages=messages,
                        temperature=temperature,
                        top_p=top_p,
                        thinking_enabled=thinking_enabled,
                        reasoning_effort=reasoning_effort,
                        llm_config=llm_config,
                        tools=None,
                        is_deepseek=is_deepseek,
                    )
                    s_stream, s_open_status, _ = await open_stream(client, summary_params, sub_cancel_event)
                    if s_open_status == "cancelled":
                        status = "cancelled"
                        final_text = final_text or "Subagent cancelled by user."
                    elif s_stream is not None:
                        s_consumer = StreamConsumer([], 0, sub_cancel_event)
                        async for ev in s_consumer.consume(s_stream):
                            ev_type = ev.get("type")
                            if ev_type in ("content", "reasoning") and ev.get("content"):
                                await _emit_subagent_event(context, {
                                    **base_ev,
                                    "status": "running",
                                    "step_type": "thinking" if ev_type == "reasoning" else "text",
                                    "content": ev["content"],
                                    "iteration": iterations,
                                })
                        if s_consumer.reasoning:
                            steps_log.append({
                                "kind": "thinking",
                                "content": _clip_step_text(s_consumer.reasoning),
                                "iteration": iterations,
                            })
                        if s_consumer.content:
                            steps_log.append({
                                "kind": "text",
                                "content": _clip_step_text(s_consumer.content),
                                "iteration": iterations,
                            })
                            all_text = s_consumer.content if not all_text else f"{all_text}\n\n{s_consumer.content}"
                            final_text = s_consumer.content
                        if s_consumer.usage:
                            total_input_tokens += int(getattr(s_consumer.usage, "prompt_tokens", 0) or 0)
                            total_output_tokens += int(getattr(s_consumer.usage, "completion_tokens", 0) or 0)
                            _record_subagent_usage(conv_uuid, use_model, s_consumer.usage)
                    break

        async def _watch_abort() -> None:
            while not sub_cancel_event.is_set():
                kind = _check_cancel_kind()
                if kind:
                    cancel_reason["kind"] = kind
                    sub_cancel_event.set()
                    if loop_task is not None and not loop_task.done():
                        loop_task.cancel()
                    return
                await asyncio.sleep(0.05)

        try:
            initial_kind = _check_cancel_kind()
            if initial_kind:
                cancel_reason["kind"] = initial_kind
                sub_cancel_event.set()
                status = "cancelled"
                final_text = "Subagent cancelled by user."
            else:
                loop_task = asyncio.create_task(_execute_subagent_loop())
                watch_task = asyncio.create_task(_watch_abort())
                try:
                    await loop_task
                except asyncio.CancelledError:
                    if not sub_cancel_event.is_set():
                        status = "cancelled"
                        raise
                    status = "cancelled"
                    final_text = final_text or "Subagent cancelled by user."
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception as e:
            logger.error(f"[Subagent:{agent_name}] Execution failed: {e}", exc_info=True)
            status = "failed"
            final_text = f"Error: Subagent execution failed: {e}"
        finally:
            if watch_task is not None and not watch_task.done():
                watch_task.cancel()
                try:
                    await watch_task
                except asyncio.CancelledError:
                    pass
            try:
                close_fn = getattr(client, "close", None)
                if callable(close_fn):
                    res = close_fn()
                    if asyncio.iscoroutine(res):
                        await res
            except Exception:
                pass

        # Reconcile cancel_reason if cancellation was observed cleanly between yields.
        if status == "cancelled" and cancel_reason["kind"] is None:
            cancel_reason["kind"] = _check_cancel_kind() or "parent"

        duration_s = time.monotonic() - start_ts
        if status == "cancelled" and cancel_reason["kind"] == "user_abort":
            summary = "Subagent manually cancelled by user."
        else:
            summary = (final_text or all_text or "(no output)").strip()

        await _emit_subagent_event(context, {
            **base_ev,
            "status": status,
            "step_type": "complete",
            "summary": summary,
            "iterations": iterations,
            "duration": round(duration_s, 3),
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
        })

        _record_subagent_transcript(
            conversation_uuid=conv_uuid,
            project_path=project_path,
            subagent_id=subagent_id,
            parent_tool_call_id=parent_tool_call_id,
            agent_name=agent_name,
            model=use_model,
            task=task_text,
            status=status,
            duration_s=duration_s,
            iterations=iterations,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
            summary=summary,
            steps=steps_log,
        )

        if status == "cancelled" and cancel_reason["kind"] == "user_abort":
            return (
                f"[Interrupted by user] The user manually cancelled the '{agent_name}' subagent "
                f"after {iterations} steps ({duration_s:.1f}s). Respect the user's cancellation "
                f"and do not automatically re-run this subagent task unless the user asks."
            )

        header = f"[Subagent: {agent_name} | {status} | {iterations} steps | {duration_s:.1f}s]"
        return f"{header}\n{summary}"
