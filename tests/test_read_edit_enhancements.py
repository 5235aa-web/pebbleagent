#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Regression checks for read_file (line numbers, encoding, local images)
and edit_file (atomic edits array, encoding & CRLF/LF preservation).

Run: python tests/test_read_edit_enhancements.py   (exit 0 = pass)
"""
import asyncio
import base64
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent_core.chat.tool_cycle import ToolCycle
from agent_core.query_state_machine import ToolExecutionContext
from agent_core.tool_executor_impl import AgentToolExecutorImpl
from agent_core.tool_impl import filesystem as fs_mod
from agent_core.tool_impl.registry import TOOL_HANDLERS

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


async def run_tests() -> int:
    tmp = tempfile.mkdtemp(prefix="pebble-read-edit-")
    try:
        ex = AgentToolExecutorImpl(project_path=tmp)

        # ---- 1. read_file line numbers & slicing ----
        sample_path = os.path.join(tmp, "sample.py")
        with open(sample_path, "wb") as f:
            f.write(b"line1 = 'a'\nline2 = 'b'\nline3 = 'c'\nline4 = 'd'\n")

        r_all = await ex._tool_read_file("sample.py")
        check(
            "read_file defaults to 1-based line numbers",
            "   1|line1 = 'a'" in r_all and "   4|line4 = 'd'" in r_all and "eol=LF" in r_all,
            r_all,
        )

        r_slice = await ex._tool_read_file("sample.py", start_line=2, end_line=3)
        check(
            "read_file start_line/end_line preserves original line numbers",
            "lines 2-3 of 4" in r_slice
            and "   2|line2 = 'b'" in r_slice
            and "   3|line3 = 'c'" in r_slice
            and "line1" not in r_slice
            and "line4" not in r_slice,
            r_slice,
        )

        r_zero = await ex._tool_read_file("sample.py", start_line=0, end_line=1)
        check(
            "read_file clamps start_line=0 to 1",
            "   1|line1 = 'a'" in r_zero and "line4" not in r_zero,
            r_zero,
        )

        r_raw = await ex._tool_read_file("sample.py", show_line_numbers=False)
        check(
            "read_file show_line_numbers=False omits line prefix",
            "\nline1 = 'a'\nline2 = 'b'" in r_raw and "   1|" not in r_raw,
            r_raw,
        )

        r_bad_range = await ex._tool_read_file("sample.py", start_line=4, end_line=2)
        check(
            "read_file rejects start_line > end_line",
            r_bad_range.startswith("Error: Invalid line range"),
            r_bad_range,
        )

        # ---- 2. Encoding auto-detection & _read_text_for_grep ----
        gbk_path = os.path.join(tmp, "gbk_file.txt")
        with open(gbk_path, "wb") as f:
            f.write("第一行：你好\r\n第二行：世界\r\n".encode("gbk"))
        r_gbk = await ex._tool_read_file("gbk_file.txt")
        check(
            "read_file decodes GBK and detects CRLF",
            "encoding=gbk" in r_gbk and "eol=CRLF" in r_gbk and "第一行：你好" in r_gbk,
            r_gbk,
        )
        check(
            "_read_text_for_grep decodes GBK",
            "第二行：世界" in (fs_mod._read_text_for_grep(gbk_path) or ""),
        )

        u16_le_path = os.path.join(tmp, "u16le.txt")
        with open(u16_le_path, "wb") as f:
            f.write(b"\xff\xfe" + "alpha\r\nbeta\r\n".encode("utf-16-le"))
        r_u16le = await ex._tool_read_file("u16le.txt")
        check(
            "read_file decodes UTF-16 LE BOM",
            "encoding=utf-16-le-bom" in r_u16le and "   1|alpha" in r_u16le and "   2|beta" in r_u16le,
            r_u16le,
        )
        check(
            "_read_text_for_grep decodes UTF-16 LE despite NUL bytes",
            "alpha" in (fs_mod._read_text_for_grep(u16_le_path) or ""),
        )

        bin_path = os.path.join(tmp, "blob.bin")
        with open(bin_path, "wb") as f:
            f.write(b"\x89BLOB\x00\x01\x02\x03")
        r_bin = await ex._tool_read_file("blob.bin")
        check(
            "read_file rejects binary file cleanly",
            r_bin.startswith("Error: Cannot read binary file as text"),
            r_bin,
        )

        # ---- 3. Local image reading & ToolCycle multimodal injection ----
        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        img_path = os.path.join(tmp, "pixel.png")
        with open(img_path, "wb") as f:
            f.write(png_1x1)

        ctx = ToolExecutionContext(
            conversation_uuid="test-img",
            agent_name="code_agent",
            project_path=tmp,
            cancel_event=asyncio.Event(),
        )
        r_img = await TOOL_HANDLERS["read_file"](ex, {"file_path": "pixel.png"}, ctx)
        check(
            "read_file attaches local image to context.pending_images",
            "Image loaded" in r_img
            and len(ctx.pending_images) == 1
            and ctx.pending_images[0]["mime"] == "image/png"
            and ctx.pending_images[0]["source"] == "file",
            r_img,
        )

        messages = [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "tc_img", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}],
            },
            {"role": "tool", "tool_call_id": "tc_img", "content": r_img},
        ]
        cycle = ToolCycle(
            executor=ex,
            cancel_event=asyncio.Event(),
            execution_order=[],
            order_index=0,
            messages=messages,
            conversation_uuid="test-img",
            agent_name="code_agent",
            project_path=tmp,
            user_message_id=1,
            tool_executions=[],
            pending_todo_events=[],
        )
        cycle._inject_pending_images(ctx.pending_images)
        last_msg = messages[-1]
        check(
            "ToolCycle injects [Visual Attachment] for read_file images",
            last_msg.get("role") == "user"
            and isinstance(last_msg.get("content"), list)
            and any(b.get("text", "").startswith("[Visual Attachment]") for b in last_msg["content"])
            and any(b.get("text", "") == "File: pixel.png" for b in last_msg["content"])
            and any(
                b.get("type") == "image_url"
                and b["image_url"]["url"].startswith("data:image/png;base64,")
                for b in last_msg["content"]
            ),
            str(last_msg),
        )

        # ---- 4. edit_file encoding & CRLF/LF preservation ----
        lf_path = os.path.join(tmp, "unix.py")
        with open(lf_path, "wb") as f:
            f.write(b"a = 1\nb = 2\n")
        r_lf = await ex._tool_edit_file("unix.py", old_string="b = 2", new_string="b = 20")
        with open(lf_path, "rb") as f:
            raw_lf = f.read()
        check(
            "edit_file preserves LF on Windows",
            r_lf.startswith("Success:") and raw_lf == b"a = 1\nb = 20\n",
            repr(raw_lf),
        )

        crlf_path = os.path.join(tmp, "win.py")
        with open(crlf_path, "wb") as f:
            f.write(b"a = 1\r\nb = 2\r\n")
        r_crlf = await ex._tool_edit_file("win.py", old_string="b = 2", new_string="b = 99")
        with open(crlf_path, "rb") as f:
            raw_crlf = f.read()
        check(
            "edit_file preserves CRLF",
            r_crlf.startswith("Success:") and raw_crlf == b"a = 1\r\nb = 99\r\n",
            repr(raw_crlf),
        )

        bom_path = os.path.join(tmp, "bom.txt")
        with open(bom_path, "wb") as f:
            f.write(b"\xef\xbb\xbfhello\r\nworld\r\n")
        await ex._tool_edit_file("bom.txt", old_string="world", new_string="pebble")
        with open(bom_path, "rb") as f:
            raw_bom = f.read()
        check(
            "edit_file preserves UTF-8 BOM and CRLF",
            raw_bom == b"\xef\xbb\xbfhello\r\npebble\r\n",
            repr(raw_bom),
        )

        await ex._tool_edit_file("gbk_file.txt", old_string="第一行：你好", new_string="第一行：再见")
        with open(gbk_path, "rb") as f:
            raw_gbk = f.read()
        check(
            "edit_file preserves GBK encoding and CRLF",
            raw_gbk == "第一行：再见\r\n第二行：世界\r\n".encode("gbk"),
            repr(raw_gbk),
        )

        u16_be_path = os.path.join(tmp, "u16be.txt")
        with open(u16_be_path, "wb") as f:
            f.write(b"\xfe\xff" + "foo\nbar\n".encode("utf-16-be"))
        await ex._tool_edit_file("u16be.txt", old_string="bar", new_string="baz")
        with open(u16_be_path, "rb") as f:
            raw_u16be = f.read()
        check(
            "edit_file preserves UTF-16 BE BOM and LF",
            raw_u16be == b"\xfe\xff" + "foo\nbaz\n".encode("utf-16-be"),
            repr(raw_u16be),
        )

        # ---- 5. edit_file atomic batch edits ----
        batch_path = os.path.join(tmp, "batch.py")
        orig_batch = (
            b"def one():\r\n"
            b"    return 1\r\n\r\n"
            b"def two():\r\n"
            b"    return 2\r\n"
        )
        with open(batch_path, "wb") as f:
            f.write(orig_batch)

        # Fail on edits[1] -> edits[0] must NOT be written
        r_fail_batch = await TOOL_HANDLERS["edit_file"](ex, {
            "file_path": "batch.py",
            "edits": [
                {"old_string": "return 1", "new_string": "return 100"},
                {"old_string": "not_existing_snippet", "new_string": "x"},
            ],
        }, None)
        with open(batch_path, "rb") as f:
            after_fail = f.read()
        check(
            "edit_file atomic batch rolls back when edits[1] fails",
            "edits[1]" in r_fail_batch and after_fail == orig_batch,
            r_fail_batch,
        )

        # Mixed search_block + old_string batch succeeds and preserves CRLF
        r_ok_batch = await TOOL_HANDLERS["edit_file"](ex, {
            "file_path": "batch.py",
            "edits": [
                {"old_string": "return 1", "new_string": "return 10"},
                {
                    "search_block": "def two():\n    return 2",
                    "replace_block": "def two():\n    return 20",
                },
            ],
        }, None)
        with open(batch_path, "rb") as f:
            after_ok = f.read()
        expected_batch = (
            b"def one():\r\n"
            b"    return 10\r\n\r\n"
            b"def two():\r\n"
            b"    return 20\r\n"
        )
        check(
            "edit_file atomic batch applies all edits and preserves CRLF",
            r_ok_batch.startswith("Success:") and "共 2 项" in r_ok_batch and after_ok == expected_batch,
            f"resp={r_ok_batch}\nbytes={after_ok!r}",
        )

        # Reject mixing edits with top-level search_block/old_string
        r_conflict = await ex._tool_edit_file(
            "batch.py", old_string="return 10", new_string="x",
            edits=[{"old_string": "return 20", "new_string": "y"}],
        )
        check(
            "edit_file rejects combining edits array with top-level arguments",
            r_conflict.startswith("Error: 不能同时传入 edits"),
            r_conflict,
        )

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nRESULT: PASS={passed} FAIL={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_tests()))
