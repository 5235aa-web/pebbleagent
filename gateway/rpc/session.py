"""Session, project-scoped file, and snapshot RPCs."""

import json

import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

# One compaction per session at a time, and never a second one that has nothing
# new to fold: a client that timed out while the gateway was still working used
# to retry into the summary the first run had already written.
_COMPACT_LOCK = threading.Lock()
_COMPACT_RUNNING: set = set()


def _refuse_compaction(raw_messages):
    """Why this compaction must not run, or None to proceed.

    Nothing said since the last summary means there is nothing to fold: a second
    pass would summarize the previous summary and leave two cards in the
    transcript. That is the state a retry lands in when the first run succeeded
    but its answer was lost to a client-side timeout. Returns the user-facing
    reason so the refusal explains itself.
    """
    summaries = [m for m in raw_messages if m.get("is_compact_summary")]
    if not summaries:
        return None
    newest = max((m.get("created_at") or 0) for m in summaries)
    said_since = [
        m for m in raw_messages
        if m.get("role") == "user"
        and not m.get("is_compact_summary")
        and (m.get("created_at") or 0) > newest
    ]
    if said_since:
        return None
    return (
        "This session was compacted a moment ago and nothing has been said since, "
        "so there is nothing new to fold. Send a message first."
    )


def handle(ctx, method):
    srv = ctx.srv
    params = ctx.params
    rid = ctx.rid

    if method == "session.create":
        # Normalise before storing: session.list filters with an exact string
        # match, so a trailing separator or a different case would hide the row
        # from the very project it belongs to. The memory map is keyed by
        # session id and must hold the project path, not the id.
        project_path = srv._norm_project_path(params.get("project_path", ""))
        session = srv._session_store.create(project_path=project_path)
        if project_path:
            srv._session_project_paths[session["session_id"]] = project_path
        # A session started on one client has to show up in the other one's list
        # without a manual refresh.
        srv.broadcast_event("session.created", {
            "session_id": session["session_id"],
            "project_path": project_path,
        })
        return {
        "id": rid,
        "result": {
        "session_id": session["session_id"],
        "info": {
        "title": session.get("title", ""),
        "model": ctx.active_model,
        # Catalogue of every skill on disk, and the subset this agent preloads
        # into its prompt. The context panel shows the second one.
        "skills": srv.load_skills_info(),
        "agent_skills": srv.load_agent_skills(),
        "tools": srv.load_tools_info(),
        }
        }
        }

    if method == "session.list":
        limit = params.get("limit", 200)
        # Normalised so a request spelled with a trailing separator still finds
        # the rows stored under the canonical path.
        project_path = srv._norm_project_path(params.get("project_path") or "") or None
        sessions = srv._session_store.list(limit, project_path=project_path)
        return {"id": rid, "result": {"sessions": sessions}}

    if method == "session.most_recent":
        recent = srv._session_store.most_recent()
        return {"id": rid, "result": recent or {}}

    if method == "session.unassigned_count":
        return {"id": rid, "result": {"count": srv._session_store.unassigned_count()}}

    if method == "session.adopt_unassigned":
        project_path = srv._norm_project_path(params.get("project_path", ""))
        if not project_path:
            return {"id": rid, "error": {"code": -32000, "message": "project_path required"}}
        adopted = srv._session_store.adopt_unassigned(project_path)
        return {"id": rid, "result": {"adopted": adopted}}

    if method == "session.resume":
        sid = params.get("session_id", "")
        session = srv._session_store.get(sid)
        if not session:
            return {"id": rid, "error": {"code": -32000, "message": f"Session not found: {sid}"}}
        # 回填内存项目映射（重启后 agent 工具路径不丢）
        spath = session.get("project_path") or ""
        if spath:
            srv._session_project_paths[sid] = srv._norm_project_path(spath)
        else:
            srv._session_project_paths.pop(sid, None)
        messages = srv._session_store.get_messages(sid, limit=999999)
        cost_summary = srv._session_store.get_cost_summary(sid)
        # [DEBUG-TOOL] 打印后端返回的消息顺序，定位工具错位
        # print(f"[DEBUG-TOOL] session.resume: sid={sid}, total_messages={len(messages)}")
        # for i, m in enumerate(messages):
        #     role = m.get("role", "?")
        #     name = m.get("name", "")
        #     content_len = len(m.get("text") or m.get("content") or "")
        #     interrupted_flag = m.get("interrupted", "")
        #     print(f"[DEBUG-TOOL]   msg[{i}] role={role} name={name if role=='tool' else 'N/A'} content_len={content_len}" + (f" interrupted={interrupted_flag}" if role == 'assistant' else f" reasoning_len={len(m.get('reasoning') or '')}" if role == 'assistant' else ""))
        # [DEBUG-SERVER] 若有中断/消息恢复问题，取消下面注释
        # for i, m in enumerate(messages):
        #     if m.get("role") == "assistant" and "interrupted" in m:
        #         print(f"[DEBUG-SERVER] session.resume: messages[{i}] assistant interrupted={m['interrupted']}, content_len={len(m.get('text','') or '')}")
        # print(f"[DEBUG-SERVER] session.resume: total messages={len(messages)}, returning to frontend")
        return {
        "id": rid,
        "result": {
        "session_id": sid,
        "project_path": spath,
        "messages": messages,
        "message_count": session.get("message_count", 0),
        "cost_summary": cost_summary,
        # A turn may still be running; the client uses this to decide whether the
        # transcript is live instead of trusting event traffic that a dropped
        # socket would have eaten.
        "running": srv.is_session_running(sid),
        "info": {
        "title": session.get("title", ""),
        "model": ctx.active_model,
        # Catalogue of every skill on disk, and the subset this agent preloads
        # into its prompt. The context panel shows the second one.
        "skills": srv.load_skills_info(),
        "agent_skills": srv.load_agent_skills(),
        "tools": srv.load_tools_info(),
        }
        }
        }

    if method == "session.subagents":
        sid = params.get("session_id", "")
        session = srv._session_store.get(sid) if sid else None
        if not session:
            return {"id": rid, "result": {"runs": []}}
        project_path = srv._norm_project_path(session.get("project_path") or "")
        try:
            from agent_core.tool_impl.subagent import load_subagent_transcripts
            runs = load_subagent_transcripts(sid, project_path)
        except Exception:
            runs = []
        return {"id": rid, "result": {"runs": runs}}

    if method == "session.subagent.delete":
        sid = str(params.get("session_id") or "").strip()
        subagent_id = str(params.get("subagent_id") or "").strip()
        if not sid or not subagent_id:
            return {"id": rid, "error": {"code": -32602, "message": "session_id and subagent_id required"}}
        session = srv._session_store.get(sid)
        project_path = srv._norm_project_path(session.get("project_path") or "") if session else None
        try:
            from agent_core.tool_impl.subagent import delete_subagent_transcript
            deleted = delete_subagent_transcript(sid, subagent_id, project_path)
        except Exception as e:
            logger.warning(f"[Server] session.subagent.delete error: {e}")
            return {"id": rid, "result": {"ok": False, "error": str(e)}}
        return {"id": rid, "result": {"ok": True, "deleted": deleted, "subagent_id": subagent_id}}

    if method == "session.snapshots":
        # The Files pane lists the snapshot points this session created. Rows are
        # grouped by `snapshot_id` (one per tool call), because a single edit can
        # touch several files and the timeline shows one entry per operation.
        sid = params.get("session_id", "")
        session = srv._session_store.get(sid) if sid else None
        if not session:
            return {"id": rid, "result": {"snapshots": [], "stats": {}}}
        project_path = srv._norm_project_path(session.get("project_path") or "")
        try:
            from agent_core.snapshot.snapshot_manager import get_snapshot_manager
            manager = get_snapshot_manager(sid, project_path)
        except Exception:
            manager = None
        if not manager:
            return {"id": rid, "result": {"snapshots": [], "stats": {}}}
        groups: dict = {}
        try:
            for record in manager.query_all_retained():
                row = record.to_db_row()
                key = row.get("snapshot_id") or ""
                group = groups.setdefault(key, {
                "id": key,
                "tool": row.get("tool_name") or "",
                "messageId": row.get("message_id") or 0,
                "files": 0,
                "paths": [],
                "createdAt": row.get("created_at") or 0,
                "reverted": False,
                })
                group["files"] += 1
                group["paths"].append(row.get("relative_path") or "")
                if row.get("revert_status") == "reverted":
                    group["reverted"] = True
            stats = manager.get_stats()
        except Exception as exc:
            logger.warning("[session.snapshots] failed: %s", exc)
            return {"id": rid, "result": {"snapshots": [], "stats": {}}}
        ordered = sorted(groups.values(), key=lambda g: (g.get("messageId") or 0), reverse=True)
        return {"id": rid, "result": {"snapshots": ordered, "stats": stats}}

    if method == "session.title":
        sid = params.get("session_id", "")
        title = params.get("title", "")
        if sid and title:
            srv._session_store.update_title(sid, title)
        return {"id": rid, "result": {"ok": True}}

    if method == "session.delete":
        sid = params.get("session_id", "")
        # 先取消该会话运行中的 agent：避免删除后 agent 继续写库
        # （曾导致：FK 崩溃 + agent_chat.db 孤儿消息 + 连接留锁连锁 "database is locked"）
        _ce = srv._cancel_events.get(sid)
        if _ce is not None:
            _ce.set()
            logger.info(f"[Server] Cancelled running agent before deleting session {sid}")
        ok = srv._session_store.delete(sid)
        if ok:
            try:
                from agent_core.state.background_processes import cleanup_session_processes
                cleanup_session_processes(sid)
            except Exception as e:
                logger.warning(f"[Server] Failed to cleanup background processes for session {sid}: {e}")
            # 彻底清理 agent_chat.db：消息（含无 msg_uuid 的）+ 成本记录 + 会话行
            try:
                from agent_core.agent_chat_history import delete_agent_conversation_full
                delete_agent_conversation_full(sid)
            except Exception as e:
                logger.warning(f"[Server] Failed to delete agent_chat data for session {sid}: {e}")
        return {"id": rid, "result": {"deleted": sid} if ok else {}}

    if method == "session.info":
        sid = params.get("session_id", "")
        session = srv._session_store.get(sid)
        if session:
            return {
            "id": rid,
            "result": {
            "session_id": sid,
            "info": {
            "title": session.get("title", ""),
            "message_count": session.get("message_count", 0),
            "model": ctx.active_model,
            "skills": srv.load_skills_info(),
            "tools": srv.load_tools_info(),
            }
            }
            }
        return {"id": rid, "result": {}}

    if method == "session.search":
        q = params.get("q", "").strip()
        limit = params.get("limit", 20)
        if not q:
            return {"id": rid, "result": {"results": [], "total": 0}}
        results = srv._session_store.search_messages(q, limit)
        return {
        "id": rid,
        "result": {"results": results, "total": len(results)},
        }

    if method == "session.export":
        sid = params.get("session_id", "")
        if not sid:
            return {"id": rid, "error": {"code": -32000, "message": "session_id required"}}
        md = srv._session_store.export_markdown(sid)
        if md is None:
            return {"id": rid, "error": {"code": -32000, "message": "Session not found or empty"}}
        return {"id": rid, "result": {"markdown": md, "session_id": sid}}

    if method == "session.export_save":
        sid = params.get("session_id", "")
        if not sid:
            return {"id": rid, "error": {"code": -32000, "message": "session_id required"}}
        md = srv._session_store.export_markdown(sid)
        if md is None:
            return {"id": rid, "error": {"code": -32000, "message": "Session not found or empty"}}
        session = srv._session_store.get(sid)
        title = (session or {}).get("title") or "New conversation"
        safe_title = "".join(c if c.isalnum() or c in " _-." else "_" for c in title)[:60]
        project_path = getattr(srv._ensure_service(), '_current_project_path', None) or str(srv._PROJECT_ROOT)
        history_dir = os.path.join(project_path, "history")
        os.makedirs(history_dir, exist_ok=True)
        filename = f"{safe_title}_{int(time.time())}.md"
        filepath = os.path.join(history_dir, filename)
        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(md)
            logger.info(f"[Server] Exported session {sid} to {filepath}")
            return {"id": rid, "result": {"filepath": filepath, "session_id": sid}}
        except Exception as e:
            logger.error(f"[Server] Export save failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}

    if method == "session.compress":
        sid = params.get("session_id", "")
        if not sid:
            return {"id": rid, "error": {"code": -32000, "message": "session_id required"}}
        raw_messages = srv._session_store.get_messages_for_context(sid, limit=999999)
        if not raw_messages:
            return {"id": rid, "result": {"success": False, "reason": "no messages"}}

        # A second pass over a session that has not moved on would only summarize
        # the previous summary. Check before taking the run lock.
        refused = _refuse_compaction(raw_messages)
        if refused:
            logger.info(f"[Server] Compress refused for {sid}: nothing new since the last summary")
            return {"id": rid, "result": {"success": False, "reason": refused}}

        with _COMPACT_LOCK:
            if sid in _COMPACT_RUNNING:
                logger.info(f"[Server] Compress refused for {sid}: already running")
                return {"id": rid, "result": {
                    "success": False,
                    "reason": "A compaction is already running for this session.",
                }}
            _COMPACT_RUNNING.add(sid)
        try:
            from agent_core.context_compressor import manual_compress, resolve_context_limit
            client, model = srv._get_llm_client(sid)

            # 转换消息格式：get_messages 返回的格式 → manual_compress 期望的格式
            messages = []
            for m in raw_messages:
                role = m.get("role", "user")
                content = m.get("text") or m.get("content") or ""
                if role == "tool":
                    # `context` 是调用参数，`text` 是工具返回。摘要需要的是返回：
                    # 只有参数只能说明"问了什么"，说不出"看到了什么"。
                    args = m.get("context") or ""
                    tool_output = m.get("text") or ""
                    body = f"{args}\n->\n{tool_output}" if tool_output else args
                    messages.append({
                        "role": "tool",
                        "content": body,
                        "tool_call_id": m.get("tool_call_id", ""),
                        "name": m.get("name", "tool"),
                    })
                elif role == "assistant":
                    msg = {"role": "assistant", "content": content}
                    if m.get("reasoning"):
                        msg["reasoning_content"] = m["reasoning"]
                    # tool_calls 带工具名与 id，压缩时靠它把 tool 消息还原成
                    # "哪个工具干的"，缺了就只能看到一堆无主的参数。
                    raw_calls = m.get("tool_calls")
                    if isinstance(raw_calls, str):
                        try:
                            raw_calls = json.loads(raw_calls)
                        except (ValueError, TypeError):
                            raw_calls = None
                    if raw_calls:
                        msg["tool_calls"] = raw_calls
                    messages.append(msg)
                else:
                    messages.append({"role": role, "content": content})

            result = manual_compress(
                messages=messages,
                # No fixed input budget: the window of the model that will write
                # the summary decides how much one request may carry, and a
                # transcript that exceeds it is summarized in parts.
                max_tokens=None,
                llm_client=client,
                llm_model=model,
                context_limit=resolve_context_limit(model),
                # The transcript is the only copy of what the fold removed, so it
                # needs both the session id and the project root to land next to
                # the session instead of in whatever cwd the gateway started in.
                session_id=sid,
                project_path=srv._session_project_paths.get(sid) or None,
            )

            if result.get("success") and result.get("compressed_messages"):
                compressed = result["compressed_messages"]
                boundary = next(
                (
                msg for msg in compressed
                if msg.get("role") == "system"
                and (msg.get("content") or "").startswith("[COMPACT_BOUNDARY:")
                ),
                None
                )
                summary = next(
                (
                msg for msg in compressed
                if msg.get("is_compact_summary")
                ),
                None
                )
                if boundary and summary:
                    summary_idx = next(
                        (i for i, msg in enumerate(compressed) if msg.get("is_compact_summary")),
                        -1,
                    )
                    kept_msgs = compressed[summary_idx + 1:] if summary_idx >= 0 else []
                    kept_count = len(kept_msgs)
                    # agent_chat.db only stores user/assistant rows (no tool rows), so
                    # exclude tool rows when deriving how many rows agent_chat.db should keep.
                    kept_agent = max(1, sum(
                        1 for msg in kept_msgs
                        if msg.get("role") in ("user", "assistant")
                        and not msg.get("is_compact_summary")
                    ))

                    # sessions.db: 插入 marker，不删除旧消息
                    saved = srv._session_store.insert_compaction_result(sid, boundary, summary, kept_count)
                    if saved:
                        logger.info(f"[Server] Compressed session {sid}: inserted markers into sessions.db (kept {kept_count})")
                    else:
                        logger.warning(f"[Server] Compressed session {sid}: sessions.db marker insert failed")

                    # agent_chat.db: 同步插入 marker
                    try:
                        from agent_core import agent_chat_history as history
                        conv = history.get_agent_conversation_by_uuid(sid)
                        if conv:
                            # 注意：不再传 kept_count——agent_chat.db 是精简库（只存 user/assistant），
                            # 用它推算 cutoff 会导致标记范围错误（历史 bug：标记 0 条、上下文不缩小）。
                            # agent_chat 版 insert 内部按"boundary 之前全部标记"语义处理。
                            ok = history.insert_compaction_result(conv["id"], boundary, summary, kept_agent)
                            if ok:
                                logger.info(f"[Server] Compressed session {sid}: synced markers to agent_chat.db")
                                try:
                                    after_tokens = int((result.get("after") or {}).get("tokens", 0) or 0)
                                    history.update_conversation_context_messages(conv["id"], after_tokens)
                                except Exception as snap_err:
                                    logger.debug(f"[Server] Context snapshot update after compact skipped: {snap_err}")
                            else:
                                logger.warning(f"[Server] Compressed session {sid}: agent_chat.db marker insert failed")
                    except Exception as e:
                        logger.warning(f"[Server] Compressed session {sid}: agent_chat.db sync error: {e}")
                else:
                    logger.warning(
                    f"[Server] Compressed session {sid}: missing boundary/summary in compressed_messages "
                    f"(count={len(compressed)})"
                    )
            else:
                logger.info(f"[Server] Compress result for {sid}: success={result.get('success')}, "
                f"reason={result.get('reason', 'none')}")

            logger.info(f"[Server] Compressed session {sid}: "
            f"{result.get('before', {}).get('tokens', '?')} -> "
            f"{result.get('after', {}).get('tokens', '?')} tokens")

            return {"id": rid, "result": result}
        except Exception as e:
            logger.error(f"[Server] Compress failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}
        finally:
            with _COMPACT_LOCK:
                _COMPACT_RUNNING.discard(sid)

    if method == "session.interrupt":
        sid = params.get("session_id", "")
        target_sids = [sid] if sid else list(srv._cancel_events.keys() | srv._running_prompt_futures.keys())
        for target_sid in target_sids:
            event = srv._cancel_events.get(target_sid)
            if event:
                event.set()

            # 真正取消正在 await LLM stream / tool 的 asyncio task，而不是只等下一块输出。
            future = srv._running_prompt_futures.get(target_sid)
            if future and not future.done():
                future.cancel()

            try:
                srv._ensure_service().cancel_chat(target_sid)
            except Exception as e:
                logger.warning(f"[Server] cancel_chat failed: {e}")
        return {"id": rid, "result": {"ok": True}}

    if method == "session.file_changes":
        """获取当前会话的所有文件变更列表"""
        sid = params.get("session_id", "")
        if not sid:
            return {"id": rid, "error": {"code": -32000, "message": "session_id required"}}
        try:
            from agent_core.snapshot.snapshot_manager import get_snapshot_manager
            from agent_core.snapshot.snapshot_diff import DiffEngine
            project_path = params.get("project_path", "") or srv._session_project_paths.get(sid, str(srv._PROJECT_ROOT))
            if params.get("project_path"):
                srv._session_project_paths[sid] = os.path.abspath(params["project_path"])
            manager = get_snapshot_manager(sid, project_path)
            if not manager:
                return {"id": rid, "result": {"files": [], "total_files": 0, "total_additions": 0, "total_deletions": 0}}
            records = manager.query_all_active()
            if not records:
                return {"id": rid, "result": {"files": [], "turns": [], "total_files": 0, "total_additions": 0, "total_deletions": 0}}
            actual_project = getattr(manager, 'project_path', project_path)
            # 每个文件当前可回退的版本数（活跃快照条数）
            active_counts = {}
            for r in records:
                if r.revert_status == 'active':
                    key = srv._resolve_snapshot_path(r.relative_path, actual_project)
                    active_counts[key] = active_counts.get(key, 0) + 1
            diff_result = DiffEngine.compute_diff(records, actual_project)
            files_out = []
            total_add = 0
            total_del = 0
            for ch in diff_result.get('changes', []):
                add_count = sum(1 for h in ch.get('hunks', []) for l in h.get('lines', []) if l.get('prefix') == '+')
                del_count = sum(1 for h in ch.get('hunks', []) for l in h.get('lines', []) if l.get('prefix') == '-')
                total_add += add_count
                total_del += del_count
                file_key = srv._resolve_snapshot_path(ch['file'], actual_project)
                files_out.append({
                "relative_path": ch['file'],
                "status": ch['status'],
                "message": ch.get('message', ''),
                "added_lines": add_count,
                "removed_lines": del_count,
                "active_count": active_counts.get(file_key, 1),
                })
            # 按路径排序
            files_out.sort(key=lambda f: f['relative_path'])

            # 按用户消息轮次 (message_id) 分组，便于前端按轮次查看本轮涉及的文件改动
            prompt_map = {}
            try:
                for msg in srv._session_store.get_messages(sid, limit=999999):
                    if msg.get("role") == "user":
                        mid = int(msg.get("id") or 0)
                        if mid:
                            raw_text = str(msg.get("text") or msg.get("content") or "").strip()
                            first_line = next((ln.strip() for ln in raw_text.splitlines() if ln.strip()), "")
                            prompt_map[mid] = (first_line[:72] + "…") if len(first_line) > 72 else first_line
            except Exception:
                prompt_map = {}

            by_msg = {}
            for r in records:
                mid = int(getattr(r, "message_id", 0) or 0)
                by_msg.setdefault(mid, []).append(r)

            sorted_mids = sorted(
                by_msg.keys(),
                key=lambda m: (max((float(getattr(x, "created_at", 0) or 0) for x in by_msg[m]), default=0.0), m),
            )
            turn_index_map = {m: idx + 1 for idx, m in enumerate(sorted_mids)}

            turns_out = []
            for mid in reversed(sorted_mids):
                t_records = by_msg[mid]
                t_counts = {}
                for r in t_records:
                    if r.revert_status == 'active':
                        key = srv._resolve_snapshot_path(r.relative_path, actual_project)
                        t_counts[key] = t_counts.get(key, 0) + 1
                t_diff = DiffEngine.compute_diff(t_records, actual_project)
                t_files = []
                t_add = 0
                t_del = 0
                for ch in t_diff.get('changes', []):
                    a = sum(1 for h in ch.get('hunks', []) for l in h.get('lines', []) if l.get('prefix') == '+')
                    d = sum(1 for h in ch.get('hunks', []) for l in h.get('lines', []) if l.get('prefix') == '-')
                    t_add += a
                    t_del += d
                    fkey = srv._resolve_snapshot_path(ch['file'], actual_project)
                    t_files.append({
                        "relative_path": ch['file'],
                        "status": ch['status'],
                        "message": ch.get('message', ''),
                        "added_lines": a,
                        "removed_lines": d,
                        "active_count": t_counts.get(fkey, 1),
                    })
                t_files.sort(key=lambda f: f['relative_path'])
                if not t_files:
                    continue
                created_at = max((float(getattr(x, "created_at", 0) or 0) for x in t_records), default=0.0)
                turns_out.append({
                    "message_id": mid,
                    "turn_index": turn_index_map.get(mid, 1),
                    "prompt": prompt_map.get(mid, ""),
                    "created_at": created_at,
                    "files": t_files,
                    "total_additions": t_add,
                    "total_deletions": t_del,
                })

            return {"id": rid, "result": {
            "files": files_out,
            "turns": turns_out,
            "total_files": len(files_out),
            "total_additions": total_add,
            "total_deletions": total_del,
            }}
        except Exception as e:
            logger.error(f"[Server] session.file_changes failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}

    if method == "session.file_accept":
        """接受所有文件变更（将活跃快照标记为已接受）"""
        sid = params.get("session_id", "")
        if not sid:
            return {"id": rid, "error": {"code": -32000, "message": "session_id required"}}
        try:
            from agent_core.snapshot.snapshot_manager import get_snapshot_manager
            project_path = params.get("project_path", "") or srv._session_project_paths.get(sid, str(srv._PROJECT_ROOT))
            if params.get("project_path"):
                srv._session_project_paths[sid] = os.path.abspath(params["project_path"])
            manager = get_snapshot_manager(sid, project_path)
            if not manager:
                return {"id": rid, "result": {"accepted": 0}}
            accepted = manager.accept_all_active()
            logger.info(f"[Server] Accepted {accepted} file changes for session {sid}")
            # The other client keeps its own change list; without this it goes on
            # showing freshly accepted files as pending.
            srv.broadcast_event("files.accepted", {"session_id": sid, "accepted": accepted})
            return {"id": rid, "result": {"accepted": accepted}}
        except Exception as e:
            logger.error(f"[Server] session.file_accept failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}

    if method == "session.file_diff":
        """获取某个文件的详细 diff"""
        sid = params.get("session_id", "")
        raw_path = params.get("relative_path", "")
        if not sid or not raw_path:
            return {"id": rid, "error": {"code": -32000, "message": "session_id and relative_path required"}}
        try:
            from agent_core.snapshot.snapshot_manager import get_snapshot_manager
            from agent_core.snapshot.snapshot_diff import DiffEngine
            project_path = params.get("project_path", "") or srv._session_project_paths.get(sid, str(srv._PROJECT_ROOT))
            if params.get("project_path"):
                srv._session_project_paths[sid] = os.path.abspath(params["project_path"])
            manager = get_snapshot_manager(sid, project_path)
            if not manager:
                return {"id": rid, "result": {"file": raw_path, "status": "error", "hunks": [], "message": "Snapshot manager not available"}}
            # 使用 manager 实例的 project_path，保证与快照记录一致
            actual_project = getattr(manager, 'project_path', project_path)
            # 取所有活跃记录，只做完整路径相等匹配；若指定 message_id 则只计算该轮快照的 diff
            all_records = manager.query_all_active()
            req_msg_id = int(params.get("message_id") or 0)
            if req_msg_id > 0:
                all_records = [r for r in all_records if int(getattr(r, "message_id", 0) or 0) == req_msg_id]
            target_abs = srv._resolve_snapshot_path(raw_path, actual_project)
            matched = [r for r in all_records if srv._snapshot_record_matches(r, target_abs, actual_project)]
            if not matched:
                return {"id": rid, "result": {"file": raw_path, "status": "noop", "hunks": [], "message": "No snapshots found for this file"}}
            diff_result = DiffEngine.compute_diff(matched, actual_project)
            for ch in diff_result.get('changes', []):
                if srv._snapshot_path_equal(ch['file'], target_abs, actual_project):
                    return {"id": rid, "result": ch}
            return {"id": rid, "result": {"file": raw_path, "status": "noop", "hunks": [], "message": "No diff available from compute_diff"}}
        except Exception as e:
            logger.error(f"[Server] session.file_diff failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}

    if method == "session.file_revert":
        """回退单个文件"""
        sid = params.get("session_id", "")
        raw_path = params.get("relative_path", "")
        if not sid or not raw_path:
            return {"id": rid, "error": {"code": -32000, "message": "session_id and relative_path required"}}
        try:
            from agent_core.snapshot.snapshot_manager import get_snapshot_manager
            from agent_core.snapshot.snapshot_executor import RevertExecutor
            project_path = params.get("project_path", "") or srv._session_project_paths.get(sid, str(srv._PROJECT_ROOT))
            if params.get("project_path"):
                srv._session_project_paths[sid] = os.path.abspath(params["project_path"])
            manager = get_snapshot_manager(sid, project_path)
            if not manager:
                return {"id": rid, "error": {"code": -32000, "message": "Snapshot manager not available"}}
            actual_project = getattr(manager, 'project_path', project_path)
            target_abs = srv._resolve_snapshot_path(raw_path, actual_project)
            executor = RevertExecutor(manager)
            # 同一文件的回退串行执行，避免并发点击时重复恢复同一条记录
            with manager._file_revert_lock:
                all_records = manager.query_all_active()
                records = [r for r in all_records if srv._snapshot_record_matches(r, target_abs, actual_project)]
                target = None
                for r in records:
                    if r.revert_status == 'active':
                        target = r
                        break
                if not target:
                    return {"id": rid, "result": {"success": False, "message": "已撤销或找不到快照记录"}}
                manager.mark_records_as_reverting([target.record_id])
                try:
                    result = executor._restore_single_file(target)
                except Exception as restore_error:
                    manager.mark_records_as_active([target.record_id])
                    logger.error(f"[Server] session.file_revert restore failed: {restore_error}")
                    return {"id": rid, "result": {"success": False, "message": f"回退失败: {restore_error}"}}
                if result.status != "success":
                    # 恢复失败：把记录放回活跃状态，允许用户重试
                    manager.mark_records_as_active([target.record_id])
                    return {"id": rid, "result": {"success": False, "message": result.message}}
                manager.mark_records_as_reverted([target.record_id], sid + "_manual")
                remaining = sum(
                    1 for r in manager.query_all_active()
                    if srv._snapshot_record_matches(r, target_abs, actual_project)
                )
                # Let the other client drop the file from its change list too.
                srv.broadcast_event("files.reverted", {"session_id": sid, "relative_path": raw_path, "remaining": remaining})
                return {"id": rid, "result": {"success": True, "message": result.message, "remaining": remaining}}
        except Exception as e:
            logger.error(f"[Server] session.file_revert failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}

    if method == "session.file_revert_all":
        """批量回退到某条消息"""
        sid = params.get("session_id", "")
        message_id = params.get("message_id", 0)
        conflict_strategy = params.get("conflict_strategy", "abort")
        if not sid or not message_id:
            return {"id": rid, "error": {"code": -32000, "message": "session_id and message_id required"}}
        try:
            from agent_core.snapshot.snapshot_manager import get_snapshot_manager
            from agent_core.snapshot.snapshot_executor import RevertExecutor
            project_path = params.get("project_path", "") or srv._session_project_paths.get(sid, str(srv._PROJECT_ROOT))
            if params.get("project_path"):
                srv._session_project_paths[sid] = os.path.abspath(params["project_path"])
            manager = get_snapshot_manager(sid, project_path)
            if not manager:
                return {"id": rid, "error": {"code": -32000, "message": "Snapshot manager not available"}}
            executor = RevertExecutor(manager)
            return {"id": rid, "result": executor.restore_batch(message_id, conflict_strategy)}
        except Exception as e:
            logger.error(f"[Server] session.file_revert_all failed: {e}")
            return {"id": rid, "error": {"code": -32000, "message": str(e)}}

    return None


    return None
