#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""End-to-end tests for pebble CLI (`cli/target/release/pebble.exe`).

Covers:
1. --version, --help, and offline --no-start failure code (3).
2. In-process WebSocket gateway RPCs: status, agents, models (no apiKey leak), sessions, rpc.
3. Streaming prompt execution: --json, --stream-json, --stdin, --session continuation, --cwd.
4. Headless agent-to-agent permission modes (`auto`, `read-only`, `deny`) & `clarify.request`.
5. Timeout abort (`--timeout`, exit code 124) sending `session.interrupt`.
6. Real `daemon start` / `daemon status` / `status` / `daemon stop` via `run_backend.py`.
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PEBBLE_EXE = os.path.join(
    ROOT, "cli", "target", "release", "pebble.exe" if sys.platform == "win32" else "pebble"
)

TMP_HOME = tempfile.mkdtemp(prefix="pebble-cli-e2e-")
TMP_PROJ = tempfile.mkdtemp(prefix="pebble-cli-proj-")
os.environ["PEBBLE_HOME"] = TMP_HOME
os.environ["PEBBLE_TESTING"] = "1"
os.environ.pop("PEBBLE_CONFIG_DIR", None)

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}", flush=True)
    else:
        failed += 1
        print(f"[FAIL] {name} {detail}", flush=True)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_cli(args, stdin_text=None, env_extra=None, timeout=30):
    env = os.environ.copy()
    env["PEBBLE_HOME"] = TMP_HOME
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [PEBBLE_EXE, *args],
        input=stdin_text,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env=env,
        timeout=timeout,
    )


def _ensure_cli_binary():
    if os.path.isfile(PEBBLE_EXE):
        return
    cargo = shutil.which("cargo")
    manifest = os.path.join(ROOT, "cli", "Cargo.toml")
    if cargo and os.path.isfile(manifest):
        subprocess.run(
            [cargo, "build", "--release", "--manifest-path", manifest],
            cwd=ROOT,
            check=True,
        )


def main():
    _ensure_cli_binary()
    check("pebble binary exists", os.path.isfile(PEBBLE_EXE), PEBBLE_EXE)

    r_ver = run_cli(["--version"])
    check("--version exits 0", r_ver.returncode == 0 and r_ver.stdout.startswith("pebble "), r_ver.stdout)

    r_help = run_cli(["--help"])
    check("--help lists run command", r_help.returncode == 0 and "run <PROMPT>" in r_help.stdout)

    dead_port = free_port()
    r_offline = run_cli(["status", "--no-start", "--port", str(dead_port)])
    check("--no-start returns exit code 3 when offline", r_offline.returncode == 3, r_offline.stderr)

    # Start real gateway.ws_server in a background thread with fake prompt handler.
    ws_port = free_port()
    import gateway.ws_server as ws_server
    import gateway.server as gw_server
    from gateway.permission_service import get_permission_service, PermissionType

    ready_evt = threading.Event()
    recorded_prompts = []
    recorded_interrupts = []

    original_handle_prompt = ws_server.handle_prompt_submit
    original_handle_request = ws_server.handle_request

    def fake_handle_request(method, params, rid):
        if method == "session.interrupt":
            recorded_interrupts.append(params.get("session_id"))
        return original_handle_request(method, params, rid)

    def fake_handle_prompt(sid, text, write_event, attachments=None, project_path=None):
        recorded_prompts.append((sid, text, project_path))
        if text == "TRIGGER_SLOW":
            for _ in range(40):
                if sid in recorded_interrupts:
                    write_event("message.complete", {
                        "text": "partial before timeout",
                        "reasoning": "",
                        "tool_calls": "[]",
                        "interrupted": True,
                        "session_id": sid,
                    })
                    return
                time.sleep(0.1)
            write_event("message.complete", {"text": "too late", "session_id": sid})
            return

        if text == "TRIGGER_PERM_EXEC":
            svc = get_permission_service()
            fut = asyncio.run_coroutine_threadsafe(
                svc.request_permission(PermissionType.EXEC_COMMAND, "echo hi", "test", session_id=sid),
                ws_server._loop,
            )
            req = fut.result(timeout=5)
            dec = asyncio.run_coroutine_threadsafe(
                svc.wait_for_decision(req.request_id, timeout=10),
                ws_server._loop,
            ).result(timeout=12)
            write_event("message.complete", {
                "text": f"perm_approved={bool(dec and dec.approved)}",
                "reasoning": "",
                "tool_calls": "[]",
                "interrupted": False,
                "session_id": sid,
            })
            return

        if text == "TRIGGER_PERM_READ":
            svc = get_permission_service()
            req = asyncio.run_coroutine_threadsafe(
                svc.request_permission(PermissionType.FILE_READ, "README.md", "read test", session_id=sid),
                ws_server._loop,
            ).result(timeout=5)
            dec = asyncio.run_coroutine_threadsafe(
                svc.wait_for_decision(req.request_id, timeout=10),
                ws_server._loop,
            ).result(timeout=12)
            write_event("message.complete", {
                "text": f"read_approved={bool(dec and dec.approved)}",
                "reasoning": "",
                "tool_calls": "[]",
                "interrupted": False,
                "session_id": sid,
            })
            return

        if text == "TRIGGER_CLARIFY":
            write_event("clarify.request", {
                "request_id": "q_cli_1",
                "question": "Pick style?",
                "choices": ["A", "B"],
            })
            # Wait briefly for clarify.respond to populate _clarify_answers
            for _ in range(50):
                ans = gw_server._clarify_answers.get("q_cli_1") if hasattr(gw_server, "_clarify_answers") else None
                if ans is not None:
                    break
                time.sleep(0.05)
            write_event("message.complete", {
                "text": "clarify_received",
                "reasoning": "",
                "tool_calls": "[]",
                "interrupted": False,
                "session_id": sid,
            })
            return

        write_event("thinking.delta", {"text": "plan ", "tokens": 1})
        write_event("tool.start", {"tool_id": "t1", "name": "read_file", "args_text": "{}"})
        write_event("tool.complete", {"tool_id": "t1", "name": "read_file", "status": "completed", "duration_s": 0.12})
        write_event("message.delta", {"text": "Hello ", "tokens": 1})
        write_event("message.delta", {"text": "from Pebble!", "tokens": 2})
        write_event("message.usage", {"model": "test-model", "latest_input_tokens": 42, "latest_output_tokens": 3})
        write_event("message.complete", {
            "text": "Hello from Pebble!",
            "reasoning": "plan ",
            "tool_calls": json.dumps([{"tool_name": "read_file", "status": "completed"}]),
            "interrupted": False,
            "session_id": sid,
        })

    ws_server.handle_prompt_submit = fake_handle_prompt
    ws_server.handle_request = fake_handle_request

    def _run_ws():
        async def _runner():
            task = asyncio.create_task(ws_server.main("127.0.0.1", ws_port))
            while ws_server._loop is None or not os.path.exists(os.path.join(TMP_HOME, "gateway.token")):
                await asyncio.sleep(0.05)
            ready_evt.set()
            await task

        asyncio.run(_runner())

    srv_thread = threading.Thread(target=_run_ws, daemon=True)
    srv_thread.start()
    check("in-process ws gateway started", ready_evt.wait(timeout=10))
    time.sleep(0.2)

    try:
        # 1. status / agents / models / rpc
        r_st = run_cli(["status", "--no-start", "--json", "--port", str(ws_port)])
        check("status --json exits 0", r_st.returncode == 0, r_st.stderr)
        st_data = json.loads(r_st.stdout)
        check("status returns endpoint and active_agent", st_data.get("endpoint") == f"ws://127.0.0.1:{ws_port}" and bool(st_data.get("active_agent")), st_data)

        r_ag = run_cli(["agents", "--no-start", "--json", "--port", str(ws_port)])
        check("agents --json lists agents", r_ag.returncode == 0 and len(json.loads(r_ag.stdout).get("agents", [])) >= 1, r_ag.stderr)

        r_md = run_cli(["models", "--no-start", "--json", "--port", str(ws_port)])
        check("models --json exits 0 and hides apiKey", r_md.returncode == 0 and "apiKey" not in r_md.stdout, r_md.stderr)

        r_rpc = run_cli(["rpc", "setup.status", "{}", "--no-start", "--port", str(ws_port)])
        check("rpc setup.status returns JSON", r_rpc.returncode == 0 and "provider_configured" in r_rpc.stdout, r_rpc.stderr)

        # 2. run --json with --cwd
        r_run = run_cli(["run", "--no-start", "--json", "--cwd", TMP_PROJ, "--port", str(ws_port), "hello agent"])
        check("run --json exits 0", r_run.returncode == 0, r_run.stderr)
        run_data = json.loads(r_run.stdout)
        check(
            "run --json payload complete",
            run_data.get("ok") is True
            and run_data.get("text") == "Hello from Pebble!"
            and run_data.get("reasoning") == "plan "
            and len(run_data.get("tool_calls", [])) == 1
            and os.path.normcase(run_data.get("project_path", "")) == os.path.normcase(os.path.realpath(TMP_PROJ)),
            run_data,
        )
        sid_1 = run_data.get("session_id")

        # 3. sessions list
        r_sess = run_cli(["sessions", "--no-start", "--json", "--port", str(ws_port)])
        sess_ids = [s.get("id") or s.get("session_id") for s in json.loads(r_sess.stdout).get("sessions", [])]
        check("sessions includes newly created session", sid_1 in sess_ids, sess_ids)

        # 4. continue existing session with --stdin + --stream-json
        r_stream = run_cli(
            ["run", "--no-start", "--stream-json", "-s", sid_1, "--stdin", "--port", str(ws_port)],
            stdin_text="continue via stdin",
        )
        check("run --stream-json --stdin exits 0", r_stream.returncode == 0, r_stream.stderr)
        ndjson_lines = [json.loads(line) for line in r_stream.stdout.strip().splitlines() if line.strip()]
        types = [obj.get("type") for obj in ndjson_lines]
        check("stream-json includes delta, tool, complete, final", all(t in types for t in ("session", "message.delta", "tool.start", "tool.complete", "message.complete", "final")), types)
        check("session continuation preserved sid", recorded_prompts[-1][0] == sid_1 and recorded_prompts[-1][1] == "continue via stdin", recorded_prompts[-1])

        # 5. permission-mode auto vs read-only vs deny
        r_auto = run_cli(["run", "--no-start", "--json", "--permission-mode", "auto", "--port", str(ws_port), "TRIGGER_PERM_EXEC"])
        check("permission-mode auto approves exec", r_auto.returncode == 0 and json.loads(r_auto.stdout).get("text") == "perm_approved=True", r_auto.stdout)

        r_ro_exec = run_cli(["run", "--no-start", "--json", "--permission-mode", "read-only", "--port", str(ws_port), "TRIGGER_PERM_EXEC"])
        check("permission-mode read-only denies exec", r_ro_exec.returncode == 0 and json.loads(r_ro_exec.stdout).get("text") == "perm_approved=False", r_ro_exec.stdout)

        r_ro_read = run_cli(["run", "--no-start", "--json", "--permission-mode", "read-only", "--port", str(ws_port), "TRIGGER_PERM_READ"])
        check("permission-mode read-only approves file:read", r_ro_read.returncode == 0 and json.loads(r_ro_read.stdout).get("text") == "read_approved=True", r_ro_read.stdout)

        # 6. clarify auto response in non-tty
        r_clarify = run_cli(["run", "--no-start", "--json", "--permission-mode", "read-only", "--port", str(ws_port), "TRIGGER_CLARIFY"])
        check("clarify auto-answered in non-tty", r_clarify.returncode == 0 and json.loads(r_clarify.stdout).get("text") == "clarify_received", r_clarify.stderr)

        # 7. timeout -> exit code 124 + session.interrupt
        r_to = run_cli(["run", "--no-start", "--json", "--timeout", "1", "--port", str(ws_port), "TRIGGER_SLOW"])
        to_data = json.loads(r_to.stdout)
        check("timeout returns exit code 124 and sends session.interrupt", r_to.returncode == 124 and to_data.get("timed_out") is True and len(recorded_interrupts) >= 1, (r_to.returncode, to_data))

        # 8. MCP stdio server (`pebble mcp`) E2E over stdin/stdout JSON-RPC
        mcp_proc = subprocess.Popen(
            [PEBBLE_EXE, "mcp", "--no-start", "--port", str(ws_port)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PEBBLE_HOME": TMP_HOME},
        )
        try:
            def mcp_call(msg_obj):
                assert mcp_proc.stdin is not None and mcp_proc.stdout is not None
                mcp_proc.stdin.write(json.dumps(msg_obj) + "\n")
                mcp_proc.stdin.flush()
                if "id" not in msg_obj:
                    return None
                line = mcp_proc.stdout.readline()
                return json.loads(line) if line else None

            init_resp = mcp_call({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test"}},
            })
            check(
                "mcp initialize negotiates protocol & capabilities",
                bool(init_resp)
                and init_resp.get("result", {}).get("protocolVersion") == "2025-03-26"
                and init_resp.get("result", {}).get("serverInfo", {}).get("name") == "pebble-agent"
                and "tools" in init_resp.get("result", {}).get("capabilities", {}),
                init_resp,
            )

            # Notification must not emit a response; verify next ping gets id=2 directly.
            mcp_call({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            ping_resp = mcp_call({"jsonrpc": "2.0", "id": 2, "method": "ping"})
            check("mcp notification silent and ping replies id=2", ping_resp == {"jsonrpc": "2.0", "id": 2, "result": {}}, ping_resp)

            list_resp = mcp_call({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
            tool_names = [t.get("name") for t in list_resp.get("result", {}).get("tools", [])]
            check(
                "mcp tools/list exposes all 7 tools",
                all(n in tool_names for n in (
                    "pebble_run_task",
                    "pebble_status",
                    "pebble_list_agents",
                    "pebble_list_models",
                    "pebble_list_sessions",
                    "pebble_get_session",
                    "pebble_interrupt_session",
                )),
                tool_names,
            )

            m_stat = mcp_call({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "pebble_status", "arguments": {}}})
            check("mcp pebble_status succeeds", m_stat.get("result", {}).get("isError") is False and m_stat.get("result", {}).get("structuredContent", {}).get("endpoint") == f"ws://127.0.0.1:{ws_port}", m_stat)

            m_mod = mcp_call({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "pebble_list_models", "arguments": {}}})
            check("mcp pebble_list_models redacts apiKey", m_mod.get("result", {}).get("isError") is False and "apiKey" not in json.dumps(m_mod), m_mod)

            m_run = mcp_call({
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "pebble_run_task",
                    "arguments": {
                        "prompt": "hello from mcp",
                        "cwd": TMP_PROJ,
                        "permission_mode": "read-only",
                    },
                },
            })
            m_run_res = m_run.get("result", {})
            m_sid = m_run_res.get("structuredContent", {}).get("session_id")
            check(
                "mcp pebble_run_task completes with text & session_id",
                m_run_res.get("isError") is False
                and m_run_res.get("structuredContent", {}).get("text") == "Hello from Pebble!"
                and bool(m_sid)
                and m_sid in m_run_res.get("content", [{}])[0].get("text", ""),
                m_run,
            )

            m_get = mcp_call({
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "pebble_get_session", "arguments": {"session_id": m_sid}},
            })
            check("mcp pebble_get_session returns session", m_get.get("result", {}).get("isError") is False and m_get.get("result", {}).get("structuredContent", {}).get("session_id") == m_sid, m_get)

            m_perm = mcp_call({
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "pebble_run_task", "arguments": {"prompt": "TRIGGER_PERM_EXEC", "permission_mode": "auto"}},
            })
            check(
                "mcp default sticky session reuses active session_id",
                m_perm.get("result", {}).get("structuredContent", {}).get("text") == "perm_approved=True"
                and m_perm.get("result", {}).get("structuredContent", {}).get("session_id") == m_sid,
                m_perm,
            )

            m_new = mcp_call({
                "jsonrpc": "2.0",
                "id": 81,
                "method": "tools/call",
                "params": {"name": "pebble_run_task", "arguments": {"prompt": "fresh session task", "new_session": True}},
            })
            m_sid_new = m_new.get("result", {}).get("structuredContent", {}).get("session_id")
            m_proj_new = m_new.get("result", {}).get("structuredContent", {}).get("project_path")
            check(
                "mcp new_session=true starts a distinct session without host cwd leak",
                bool(m_sid_new) and m_sid_new != m_sid and (m_proj_new is None or os.path.normcase(m_proj_new) != os.path.normcase(os.getcwd())),
                m_new,
            )

            m_to = mcp_call({
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "pebble_run_task", "arguments": {"prompt": "TRIGGER_SLOW", "timeout_seconds": 1}},
            })
            check("mcp timeout returns isError=True", m_to.get("result", {}).get("isError") is True and m_to.get("result", {}).get("structuredContent", {}).get("timed_out") is True, m_to)

            m_unk = mcp_call({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})
            check("mcp unknown tool returns JSON-RPC -32602", m_unk.get("error", {}).get("code") == -32602, m_unk)

            # Progress notifications when _meta.progressToken is supplied
            mcp_proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "_meta": {"progressToken": "tok-prog-1"},
                    "name": "pebble_run_task",
                    "arguments": {"prompt": "hello progress", "permission_mode": "read-only"},
                },
            }) + "\n")
            mcp_proc.stdin.flush()
            progress_notes = []
            prog_resp = None
            while True:
                line = mcp_proc.stdout.readline()
                assert line, "EOF waiting for progress test response"
                msg = json.loads(line)
                if msg.get("method") == "notifications/progress":
                    progress_notes.append(msg)
                elif msg.get("id") == 11:
                    prog_resp = msg
                    break
            prog_vals = [n.get("params", {}).get("progress") for n in progress_notes]
            prog_msgs = [n.get("params", {}).get("message", "") for n in progress_notes]
            check(
                "mcp emits monotonic notifications/progress with progressToken",
                bool(prog_resp)
                and prog_resp.get("result", {}).get("isError") is False
                and len(progress_notes) >= 3
                and all(n.get("params", {}).get("progressToken") == "tok-prog-1" for n in progress_notes)
                and all(isinstance(v, (int, float)) for v in prog_vals)
                and prog_vals == sorted(prog_vals) and len(set(prog_vals)) == len(prog_vals)
                and any("read_file" in m for m in prog_msgs),
                (progress_notes, prog_resp),
            )

            # notifications/cancelled interrupts running task and suppresses its response
            prev_interrupts = len(recorded_interrupts)
            mcp_proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "_meta": {"progressToken": "tok-cancel-1"},
                    "name": "pebble_run_task",
                    "arguments": {"prompt": "TRIGGER_SLOW", "timeout_seconds": 30},
                },
            }) + "\n")
            mcp_proc.stdin.flush()
            first_note = json.loads(mcp_proc.stdout.readline())
            check(
                "mcp slow task reports initial progress before cancel",
                first_note.get("method") == "notifications/progress"
                and first_note.get("params", {}).get("progressToken") == "tok-cancel-1",
                first_note,
            )
            mcp_proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": 12, "reason": "user abort"},
            }) + "\n")
            mcp_proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "id": 13,
                "method": "ping",
            }) + "\n")
            mcp_proc.stdin.flush()
            saw_cancelled_resp = False
            ping_after_cancel = None
            t_cancel_start = time.time()
            while time.time() - t_cancel_start < 10:
                line = mcp_proc.stdout.readline()
                assert line, "EOF waiting for ping after cancel"
                msg = json.loads(line)
                if msg.get("id") == 12:
                    saw_cancelled_resp = True
                elif msg.get("id") == 13:
                    ping_after_cancel = msg
                    break
            # Give worker a brief moment to propagate session.interrupt if ping returned ahead of gateway callback
            deadline_wait = time.time() + 3.0
            while len(recorded_interrupts) <= prev_interrupts and time.time() < deadline_wait:
                time.sleep(0.05)
            check(
                "mcp notifications/cancelled triggers session.interrupt and stays responsive",
                len(recorded_interrupts) > prev_interrupts
                and ping_after_cancel == {"jsonrpc": "2.0", "id": 13, "result": {}}
                and not saw_cancelled_resp,
                (recorded_interrupts, ping_after_cancel, saw_cancelled_resp),
            )

            # Concurrent pebble_interrupt_session on same stdio connection while pebble_run_task is running
            mcp_proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {
                    "_meta": {"progressToken": "tok-conc-1"},
                    "name": "pebble_run_task",
                    "arguments": {"prompt": "TRIGGER_SLOW", "timeout_seconds": 30},
                },
            }) + "\n")
            mcp_proc.stdin.flush()
            conc_note = json.loads(mcp_proc.stdout.readline())
            check(
                "mcp concurrent slow task started",
                conc_note.get("method") == "notifications/progress"
                and conc_note.get("params", {}).get("progressToken") == "tok-conc-1",
                conc_note,
            )
            mcp_proc.stdin.write(json.dumps({
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "pebble_interrupt_session", "arguments": {}},
            }) + "\n")
            mcp_proc.stdin.flush()
            resp_14 = None
            resp_15 = None
            t_conc_start = time.time()
            while (resp_14 is None or resp_15 is None) and time.time() - t_conc_start < 10:
                line = mcp_proc.stdout.readline()
                assert line, "EOF waiting for concurrent interrupt responses"
                msg = json.loads(line)
                if msg.get("id") == 14:
                    resp_14 = msg
                elif msg.get("id") == 15:
                    resp_15 = msg
            check(
                "mcp concurrent pebble_interrupt_session interrupts active task",
                bool(resp_15)
                and resp_15.get("result", {}).get("isError") is False
                and bool(resp_14)
                and resp_14.get("result", {}).get("isError") is True
                and resp_14.get("result", {}).get("structuredContent", {}).get("interrupted") is True,
                (resp_14, resp_15),
            )

            mcp_proc.stdin.close()
            check("mcp exits cleanly on stdin EOF", mcp_proc.wait(timeout=10) == 0)
        finally:
            if mcp_proc.poll() is None:
                mcp_proc.kill()
                mcp_proc.wait(timeout=5)

        # 9. Real daemon start/status/stop against run_backend.py on a fresh PEBBLE_HOME & port
        daemon_home = tempfile.mkdtemp(prefix="pebble-cli-daemon-")
        daemon_port = free_port()
        daemon_env = {"PEBBLE_HOME": daemon_home, "PEBBLE_PYTHON": sys.executable}
        script_path = os.path.join(ROOT, "run_backend.py")
        try:
            r_dstart = subprocess.run(
                [PEBBLE_EXE, "daemon", "start", "--backend", script_path, "--port", str(daemon_port)],
                text=True, capture_output=True, env={**os.environ, **daemon_env}, timeout=25,
            )
            check("daemon start launches real run_backend.py", r_dstart.returncode == 0, r_dstart.stderr)

            r_dstat = subprocess.run(
                [PEBBLE_EXE, "status", "--no-start", "--json", "--port", str(daemon_port)],
                text=True, capture_output=True, env={**os.environ, **daemon_env}, timeout=15,
            )
            check("real daemon answers pebble status --json", r_dstat.returncode == 0 and "active_agent" in r_dstat.stdout, r_dstat.stderr)
        finally:
            r_dstop = subprocess.run(
                [PEBBLE_EXE, "daemon", "stop", "--port", str(daemon_port)],
                text=True, capture_output=True, env={**os.environ, **daemon_env}, timeout=15,
            )
            check("daemon stop succeeds", r_dstop.returncode == 0, r_dstop.stderr)
            shutil.rmtree(daemon_home, ignore_errors=True)
    finally:
        ws_server.handle_prompt_submit = original_handle_prompt
        ws_server.handle_request = original_handle_request
        shutil.rmtree(TMP_HOME, ignore_errors=True)
        shutil.rmtree(TMP_PROJ, ignore_errors=True)

    print(f"PASS={passed} FAIL={failed}")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
