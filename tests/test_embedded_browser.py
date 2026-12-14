#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Embedded browser bridge, multi-tab, visual screenshot, and web_search removal verification.

Run: python tests/test_embedded_browser.py   (exit 0 = pass)
"""
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent_core.chat.tool_cycle import ToolCycle
from agent_core.query_state_machine import ToolExecutionContext
from agent_core.tool_concurrency import is_concurrency_safe
from agent_core.tool_definitions import get_tools_definition
from agent_core.tool_executor_impl import AgentToolExecutorImpl
from agent_core.tool_impl.registry import TOOL_HANDLERS
from gateway import browser_bridge
from gateway.permission_manager import PermissionManager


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

    schema_names = {t["function"]["name"] for t in get_tools_definition()}
    legacy_browser_tools = {
        "browser_search",
        "browser_navigate",
        "browser_snapshot",
        "browser_screenshot",
        "browser_click",
        "browser_hover",
        "browser_press_key",
        "browser_select",
        "browser_type",
        "browser_scroll",
        "browser_wait",
        "browser_back",
        "browser_tabs",
        "browser_new_tab",
        "browser_switch_tab",
        "browser_close_tab",
    }

    check("web_search removed from schema", "web_search" not in schema_names)
    check("web_search removed from handlers", "web_search" not in TOOL_HANDLERS)
    check("web_search removed from readonly allowlist", "web_search" not in PermissionManager.READONLY_TOOLS)
    check("fetch_url preserved in schema", "fetch_url" in schema_names)
    check("fetch_url preserved in handlers", "fetch_url" in TOOL_HANDLERS)
    check("browser_download preserved in schema", "browser_download" in schema_names)
    check("unified browser tool in schema", "browser" in schema_names)
    check("unified browser tool in handlers", "browser" in TOOL_HANDLERS)
    check("legacy split browser_* tools absent from schema", not (legacy_browser_tools & schema_names), str(legacy_browser_tools & schema_names))
    check("legacy split browser_* tools absent from handlers", not (legacy_browser_tools & set(TOOL_HANDLERS)), str(legacy_browser_tools & set(TOOL_HANDLERS)))
    check("unified browser runs serially", not is_concurrency_safe("browser", {}))

    ex = AgentToolExecutorImpl(project_path=ROOT)

    async def run_bridge_tests():
        browser_bridge.set_test_sender(None)
        res_offline = await ex._tool_browser(action="search", params={"query": "python asyncio"})
        check(
            "offline desktop error is explicit",
            res_offline.startswith("Error:") and "not connected" in res_offline,
            res_offline,
        )

        # Help & self-healing validation checks (no desktop required)
        help_all = await ex._tool_browser(action="help")
        check(
            "help lists all actions under MAX_TOOL_OUTPUT_CONTEXT_CHARS",
            "## Embedded Browser (`browser`) Actions" in help_all and "`select`:" in help_all and len(help_all) <= 2000,
            f"len={len(help_all)}",
        )
        import json as _json
        from agent_core.agent_chat_service_v2 import AgentChatServiceV2
        from agent_core.agent_loader import load_agent_yaml
        svc = AgentChatServiceV2.__new__(AgentChatServiceV2)
        svc._mcp_initialized = False
        svc._mcp_manager = None
        code_def = load_agent_yaml("code_agent")
        s1 = _json.dumps(svc._get_tools_definition(code_def), ensure_ascii=False)
        s2 = _json.dumps(svc._get_tools_definition(code_def), ensure_ascii=False)
        check("tool schemas remain byte-identical across calls (KV cache safe)", s1 == s2)
        help_click = await ex._tool_browser(action="help", params={"topic": "click"})
        check("help topic returns single action signature", "coordinate_space" in help_click and "Example:" in help_click, help_click)
        bad_act = await ex._tool_browser(action="unknown_op")
        check("unknown action error suggests valid actions", bad_act.startswith("Error:") and "Valid actions:" in bad_act, bad_act)
        bad_param = await ex._tool_browser(action="click", params={"bogus": 1})
        check("unknown param triggers self-healing signature hint", bad_param.startswith("Error:") and "Example:" in bad_param, bad_param)

        recorded = []
        state = {
            "active_tab": "tab-1",
            "tabs": [{"tabId": "tab-1", "label": "embedded-browser-tab-1", "url": "https://www.google.com/?hl=en", "title": "Google", "loading": False, "canGoBack": False, "canGoForward": False}],
            "google_captcha": True,
            "logs": [],
            "last_read_seq": 0,
        }

        def tab_snapshot_payload():
            cur = next((t for t in state["tabs"] if t["tabId"] == state["active_tab"]), state["tabs"][0])
            return {
                "tabId": cur["tabId"],
                "activeTabId": state["active_tab"],
                "tabs": list(state["tabs"]),
                "url": cur["url"],
                "title": cur["title"],
                "canGoBack": False,
                "canGoForward": False,
            }

        def fake_sender(payload):
            recorded.append(payload)
            rid = payload["request_id"]
            action = payload["action"]
            params = payload["params"]
            if action == "navigate":
                tid = params.get("tab_id") or state["active_tab"]
                for t in state["tabs"]:
                    if t["tabId"] == tid:
                        t["url"] = params["url"]
                        t["title"] = "Search"
                browser_bridge.submit_result(rid, True, tab_snapshot_payload())
            elif action == "list_tabs":
                browser_bridge.submit_result(rid, True, tab_snapshot_payload())
            elif action == "new_tab":
                tid = f"tab-{len(state['tabs']) + 1}"
                url = params.get("url") or "https://www.google.com/?hl=en"
                state["tabs"].append({
                    "tabId": tid,
                    "label": f"embedded-browser-{tid}",
                    "url": url,
                    "title": "New Page",
                    "loading": False,
                    "canGoBack": False,
                    "canGoForward": False,
                })
                if params.get("activate", True):
                    state["active_tab"] = tid
                info = tab_snapshot_payload()
                info["tabId"] = tid
                browser_bridge.submit_result(rid, True, info)
            elif action == "switch_tab":
                state["active_tab"] = params["tab_id"]
                browser_bridge.submit_result(rid, True, tab_snapshot_payload())
            elif action == "close_tab":
                tid = params["tab_id"]
                state["tabs"] = [t for t in state["tabs"] if t["tabId"] != tid]
                if state["active_tab"] == tid and state["tabs"]:
                    state["active_tab"] = state["tabs"][0]["tabId"]
                browser_bridge.submit_result(rid, True, tab_snapshot_payload())
            elif action == "screenshot":
                cur = next((t for t in state["tabs"] if t["tabId"] == (params.get("tab_id") or state["active_tab"])), state["tabs"][0])
                browser_bridge.submit_result(
                    rid,
                    True,
                    {
                        "tabId": cur["tabId"],
                        "url": cur["url"],
                        "title": cur["title"],
                        "mime": "image/png",
                        "base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
                        "byteLen": 68,
                        "width": 1500,
                        "height": 900,
                    },
                )
            elif action == "cdp":
                browser_bridge.submit_result(rid, True, {})
            elif action == "eval":
                script = params.get("script", "")
                cur = next((t for t in state["tabs"] if t["tabId"] == (params.get("tab_id") or state["active_tab"])), state["tabs"][0])
                if "li.b_algo" in script:
                    if "google.com" in cur["url"]:
                        browser_bridge.submit_result(rid, True, [])
                    else:
                        browser_bridge.submit_result(
                            rid,
                            True,
                            [{"title": "Python Docs", "url": "https://docs.python.org/3/", "snippet": "Official docs"}],
                        )
                elif "window.innerWidth" in script and "dpr" in script and "MAX_REFS" not in script:
                    browser_bridge.submit_result(rid, True, {"w": 1000, "h": 600, "dpr": 1.5})
                elif "devicePixelRatio" in script and "MAX_REFS" not in script:
                    browser_bridge.submit_result(rid, True, {"dpr": 1.5})
                elif "getBoundingClientRect" in script and "MAX_REFS" not in script and "wantGone" not in script:
                    browser_bridge.submit_result(rid, True, {"ok": True, "x": 120.5, "y": 240.0})
                elif "HTMLSelectElement.prototype" in script:
                    browser_bridge.submit_result(rid, True, {"ok": True, "value": "cn", "text": "China", "index": 1})
                elif "canScroll" in script:
                    browser_bridge.submit_result(rid, True, {"ok": True, "container": "div", "scrollTop": 400, "scrollHeight": 1200, "clientHeight": 300})
                elif "wantGone" in script:
                    state["wait_polls"] = state.get("wait_polls", 0) + 1
                    browser_bridge.submit_result(rid, True, {"ok": state["wait_polls"] >= 2, "selPresent": state["wait_polls"] >= 2, "txtPresent": True})
                elif "MAX_REFS" in script:
                    is_google = "google.com" in cur["url"]
                    is_captcha = is_google and state["google_captcha"]
                    browser_bridge.submit_result(
                        rid,
                        True,
                        {
                            "url": "chrome-error://chromewebdata/" if (is_google and not is_captcha) else cur["url"],
                            "title": "Google" if is_google else "python - Search",
                            "captcha": is_captcha,
                            "viewport": {"cssWidth": 1000, "cssHeight": 600, "dpr": 1.5},
                            "totalElements": 2,
                            "elementOffset": 0,
                            "elements": [
                                {"ref": 1, "tag": "a", "type": "", "text": "Python Docs", "href": "https://docs.python.org/3/", "placeholder": "", "value": ""},
                                {"ref": 2, "tag": "select", "type": "", "text": "", "href": "", "placeholder": "", "value": "us", "options": [{"value": "us", "text": "US", "selected": True}, {"value": "cn", "text": "China", "selected": False}]},
                            ],
                            "textLength": 24,
                            "textOffset": 0,
                            "text": "unusual traffic" if is_captcha else ("" if is_google else "Python Docs Official docs"),
                        },
                    )
                else:
                    browser_bridge.submit_result(rid, True, {"ok": True})
            elif action == "back":
                browser_bridge.submit_result(rid, True, tab_snapshot_payload())
            elif action == "get_logs":
                only_new = bool(params.get("only_new", False))
                include_warnings = bool(params.get("include_warnings", True))
                clear = bool(params.get("clear", False))
                limit = int(params.get("limit", 60))
                all_logs = list(state["logs"])
                filtered = [
                    item for item in all_logs
                    if (not only_new or item["seq"] > state["last_read_seq"])
                    and (include_warnings or item["level"] != "warning")
                ][-limit:]
                if only_new and all_logs:
                    state["last_read_seq"] = max(state["last_read_seq"], all_logs[-1]["seq"])
                if clear:
                    state["logs"] = []
                    state["last_read_seq"] = all_logs[-1]["seq"] if all_logs else state["last_read_seq"]
                err_cnt = sum(1 for item in filtered if item["kind"] == "network" or item["level"] != "warning")
                warn_cnt = sum(1 for item in filtered if item["kind"] != "network" and item["level"] == "warning")
                net_cnt = sum(1 for item in filtered if item["kind"] == "network")
                cur = next((t for t in state["tabs"] if t["tabId"] == (params.get("tab_id") or state["active_tab"])), state["tabs"][0])
                browser_bridge.submit_result(
                    rid,
                    True,
                    {
                        "tabId": cur["tabId"],
                        "url": cur["url"],
                        "totalBuffered": len(all_logs),
                        "returnedCount": len(filtered),
                        "errorCount": err_cnt,
                        "warningCount": warn_cnt,
                        "networkErrorCount": net_cnt,
                        "entries": filtered,
                    },
                )

        browser_bridge.set_test_sender(fake_sender)
        try:
            # 1. Google CAPTCHA stops immediately and prompts user instead of falling back
            captcha_out = await ex._tool_browser(action="search", params={"query": "python"})
            captcha_navs = [p["params"]["url"] for p in recorded if p["action"] == "navigate"]
            check("google captcha stops without falling back to bing", len(captcha_navs) == 1 and "google.com" in captcha_navs[0], str(captcha_navs))
            check("google captcha alerts user to open browser panel", "CAPTCHA" in captcha_out and "embedded browser panel" in captcha_out, captcha_out[:240])

            # 2. Google non-CAPTCHA failure still falls back to Bing US (also test top-level fallback params)
            recorded.clear()
            state["google_captcha"] = False
            search_out = await ex._tool_browser(action="search", raw_args={"action": "search", "query": "python"})
            nav_urls = [p["params"]["url"] for p in recorded if p["action"] == "navigate"]
            check("browser search tries google first", len(nav_urls) >= 1 and "google.com" in nav_urls[0], str(nav_urls))
            check("browser search falls back to bing US on load error", len(nav_urls) >= 2 and "bing.com" in nav_urls[1] and "setmkt=en-US" in nav_urls[1], str(nav_urls))
            check("browser search returns structured results", "Python Docs" in search_out and "https://docs.python.org/3/" in search_out, search_out[:220])
            check("browser search returns element refs", "[1] a" in search_out, search_out[:220])

            # 3. Multi-tab lifecycle via unified dispatcher
            tabs_out = await ex._tool_browser(action="tabs")
            check("browser tabs lists initial tab", "tab-1" in tabs_out, tabs_out)

            new_tab_out = await ex._tool_browser(action="new_tab", params={"url": "https://docs.python.org/3/", "activate": True})
            check("browser new_tab opens tab-2", "tab-2" in new_tab_out, new_tab_out[:220])

            sw_out = await ex._tool_browser(action="switch_tab", params={"tab_id": "tab-1"})
            check("browser switch_tab switches to tab-1", "[*] tab-1:" in sw_out, sw_out[:220])

            cl_out = await ex._tool_browser(action="close_tab", params={"tab_id": "tab-2"})
            check("browser close_tab removes tab-2", "tab-2" not in cl_out and "tab-1" in cl_out, cl_out)

            # 4. Visual screenshot + ToolCycle multimodal message injection
            ctx = ToolExecutionContext(
                conversation_uuid="test-vis",
                agent_name="code_agent",
                project_path=ROOT,
                cancel_event=asyncio.Event(),
            )
            shot_out = await ex._tool_browser(action="screenshot", params={}, context=ctx)
            check("browser screenshot attaches image to context", len(ctx.pending_images) == 1 and "Screenshot captured" in shot_out, shot_out)

            messages = [{"role": "assistant", "content": None, "tool_calls": [{"id": "tc_1", "type": "function", "function": {"name": "browser", "arguments": '{"action": "screenshot"}'}}]}]
            cycle = ToolCycle(
                executor=ex,
                cancel_event=asyncio.Event(),
                execution_order=[],
                order_index=0,
                messages=messages,
                conversation_uuid="test-vis",
                agent_name="code_agent",
                project_path=ROOT,
                user_message_id=1,
                tool_executions=[],
                pending_todo_events=[],
            )
            from agent_core.tool_orchestrator import ToolExecutionResult
            cycle.results["tc_1"] = ToolExecutionResult(
                tool_call_id="tc_1",
                tool_name="browser",
                status="completed",
                input='{"action": "screenshot"}',
                output=shot_out,
                duration=12,
            )
            messages.append({"role": "tool", "tool_call_id": "tc_1", "content": shot_out})
            cycle._inject_pending_images(ctx.pending_images)
            last_msg = messages[-1]
            has_img = (
                last_msg.get("role") == "user"
                and isinstance(last_msg.get("content"), list)
                and any(b.get("type") == "image_url" and str(b["image_url"]["url"]).startswith("data:image/png;base64,") for b in last_msg["content"])
            )
            check("ToolCycle injects multimodal user image_url message", has_img, str(last_msg))

            # 5. Interaction tools via unified dispatcher
            click_out = await ex._tool_browser(action="click", params={"ref": 1})
            check("browser click returns updated snapshot", "## Page:" in click_out, click_out[:200])
            check("snapshot renders select options", "[options:" in click_out and "cn(China)" in click_out, click_out)

            recorded.clear()
            coord_click_out = await ex._tool_browser(action="click", params={"x": 300, "y": 150, "coordinate_space": "image", "double_click": True})
            cdp_clicks = [p for p in recorded if p["action"] == "cdp" and p["params"].get("method") == "Input.dispatchMouseEvent"]
            check(
                "browser click(x, y, image) scales by DPR and dispatches double click",
                "## Page:" in coord_click_out
                and len(cdp_clicks) == 5
                and cdp_clicks[1]["params"]["params"]["x"] == 200.0
                and cdp_clicks[3]["params"]["params"]["clickCount"] == 2,
                str(cdp_clicks),
            )

            recorded.clear()
            hover_out = await ex._tool_browser(action="hover", params={"ref": 1})
            hover_cdp = [p for p in recorded if p["action"] == "cdp" and p["params"]["params"].get("type") == "mouseMoved"]
            check("browser hover moves mouse to element center", "[Hovered at (120.5, 240.0)]" in hover_out and len(hover_cdp) == 1, hover_out[:200])

            recorded.clear()
            key_out = await ex._tool_browser(action="press_key", params={"key": "Ctrl+A", "ref": 1})
            key_cdp = [p for p in recorded if p["action"] == "cdp" and p["params"].get("method") == "Input.dispatchKeyEvent"]
            check(
                "browser press_key sends keyDown+keyUp with Ctrl+A command",
                "[Pressed Ctrl+A]" in key_out
                and len(key_cdp) == 2
                and key_cdp[0]["params"]["params"].get("modifiers") == 2
                and key_cdp[0]["params"]["params"].get("commands") == ["selectAll"],
                str(key_cdp),
            )

            sel_out = await ex._tool_browser(action="select", params={"ref": 2, "label": "China"})
            check("browser select selects option and returns snapshot", "[Selected option 'cn' (China)]" in sel_out, sel_out[:200])

            type_out = await ex._tool_browser(action="type", params={"text": "asyncio", "ref": 1, "submit": True})
            check("browser type returns updated snapshot", "## Page:" in type_out, type_out[:200])

            scroll_out = await ex._tool_browser(action="scroll", params={"direction": "down", "amount": 500, "ref": 1})
            check("browser scroll container reports scroll position", "[Scrolled <div>: 400+300/1200px]" in scroll_out, scroll_out[:200])

            wait_out = await ex._tool_browser(action="wait", params={"selector": ".loaded", "timeout_ms": 2000})
            check("browser wait polls until satisfied", "[Wait satisfied in" in wait_out and "## Page:" in wait_out, wait_out[:200])

            back_out = await ex._tool_browser(action="back")
            check("browser back returns updated snapshot", "## Page:" in back_out, back_out[:200])

            bad_nav = await ex._tool_browser(action="navigate", params={"url": "ftp://example.com"})
            check("browser navigate rejects non-http scheme", bad_nav.startswith("Error:"), bad_nav)

            # 6. Runtime error telemetry: passive snapshot surfacing & explicit logs action
            from agent_core.tool_impl.browser import READONLY_BROWSER_ACTIONS
            check("logs action is registered as read-only", "logs" in READONLY_BROWSER_ACTIONS)

            state["logs"].extend([
                {
                    "seq": 1,
                    "timestampMs": 1000,
                    "kind": "console",
                    "level": "error",
                    "message": "Uncaught console error",
                    "url": "http://localhost:5173/src/App.tsx",
                    "line": 12,
                    "column": 5,
                },
                {
                    "seq": 2,
                    "timestampMs": 1005,
                    "kind": "console",
                    "level": "warning",
                    "message": "Minor deprecation warning",
                    "url": "http://localhost:5173/src/App.tsx",
                    "line": 18,
                    "column": 2,
                },
                {
                    "seq": 3,
                    "timestampMs": 1010,
                    "kind": "exception",
                    "level": "error",
                    "message": "ReferenceError: missingFn is not defined",
                    "url": "http://localhost:5173/src/main.ts",
                    "line": 42,
                    "column": 9,
                },
                {
                    "seq": 4,
                    "timestampMs": 1020,
                    "kind": "network",
                    "level": "http_error",
                    "message": "HTTP 500 Internal Server Error",
                    "url": "http://localhost:5173/api/save",
                    "status": 500,
                    "method": "POST",
                    "resourceType": "Fetch",
                },
            ])
            snap_with_errs = await ex._tool_browser(action="snapshot")
            check(
                "snapshot surfaces new console, exception, and network errors without warning noise",
                "### Runtime Errors (3 new):" in snap_with_errs
                and "[console:error] Uncaught console error" in snap_with_errs
                and "[exception] ReferenceError: missingFn is not defined" in snap_with_errs
                and "[network] HTTP 500 Internal Server Error — POST http://localhost:5173/api/save (Fetch)" in snap_with_errs
                and "Minor deprecation warning" not in snap_with_errs,
                snap_with_errs,
            )

            snap_repeat = await ex._tool_browser(action="snapshot")
            check(
                "subsequent snapshot does not repeat already-consumed errors",
                "### Runtime Errors" not in snap_repeat,
                snap_repeat,
            )

            logs_all = await ex._tool_browser(action="logs")
            check(
                "explicit browser logs returns all buffered errors and warnings",
                "Returned: 4 (errors: 3, network_errors: 1, warnings: 1; buffered: 4)" in logs_all
                and "Minor deprecation warning" in logs_all
                and "Uncaught console error" in logs_all,
                logs_all,
            )

            logs_cleared = await ex._tool_browser(action="logs", params={"clear": True})
            logs_after_clear = await ex._tool_browser(action="logs")
            check(
                "browser logs clear=true empties tab telemetry buffer",
                "Returned: 4" in logs_cleared and "No matching console errors" in logs_after_clear,
                (logs_cleared, logs_after_clear),
            )
        finally:
            browser_bridge.set_test_sender(None)

    asyncio.run(run_bridge_tests())
    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
