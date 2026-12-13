"""Shell, PowerShell and inline code execution."""

import asyncio
import logging
import os
import signal
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional


from ..code_destructive_guard import scan_code_for_destructive_behavior
from ..query_state_machine import ToolExecutionContext
from ..state.background_processes import (
    DEFAULT_OUTPUT_MAX_CHARS,
    get_background_process_manager,
    strip_ansi,
    terminate_process_tree,
)
from ..state.tool_runtime import emit_tool_output, is_tool_aborted

logger = logging.getLogger(__name__)


class ToolUserAbortedError(Exception):
    """Raised when the user manually aborts a single running terminal tool."""

    def __init__(self, stdout: str = "", stderr: str = ""):
        super().__init__("Aborted by user")
        self.stdout = stdout
        self.stderr = stderr


def _format_user_abort_message(stdout: str, stderr: str) -> str:
    parts: List[str] = []
    if stdout and stdout.strip():
        parts.append(stdout.rstrip())
    if stderr and stderr.strip():
        parts.append(f"[Error]: {stderr.rstrip()}")
    partial = "\n".join(parts).strip()
    if len(partial) > 4000:
        partial = "...(truncated)...\n" + partial[-4000:]
    header = (
        "[Interrupted by user] The user manually terminated this terminal command while it was running.\n"
        "Do NOT automatically retry the same command. Inspect the partial output below, summarize what happened, "
        "or ask the user how they want to proceed."
    )
    if partial:
        return f"{header}\n\n[Partial Output]:\n{partial}"
    return f"{header}\n\n[Partial Output]: (none)"



class ExecutionToolsMixin:

    async def _terminate_process(self, process) -> None:
        """尽力终止进程及其子进程"""
        await terminate_process_tree(process)


    async def _run_subprocess_exec(
        self,
        command,
        timeout: float,
        context: Optional[ToolExecutionContext] = None,
        cwd: Optional[str] = None,
        shell: bool = False,
    ) -> tuple[int, str, str]:
        """以可取消、流式输出的方式运行子进程

        双线程持续排空 stdout/stderr 管道（防止 Windows 4KB 缓冲写满阻塞），
        并按约 80ms 节流推送增量日志到前端；同时支持：
        - context.cancel_event（整轮对话取消 -> raise CancelledError）
        - tool_runtime.is_tool_aborted(tool_id)（用户手动中断当前终端 -> raise ToolUserAbortedError）
        """
        import codecs

        popen_kwargs: Dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": cwd or self._current_project_path,
        }
        if shell:
            popen_kwargs["shell"] = True
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True

        process = subprocess.Popen(command, **popen_kwargs)
        start_time = time.time()
        session_id = getattr(context, "conversation_uuid", None) if context is not None else None
        tool_id = getattr(context, "current_tool_id", None) if context is not None else None

        stdout_parts: List[str] = []
        stderr_parts: List[str] = []
        live_buf: List[str] = []
        buf_lock = threading.Lock()

        def _drain(pipe, sink: List[str]) -> None:
            if pipe is None:
                return
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            read_fn = getattr(pipe, "read1", pipe.read)
            try:
                while True:
                    raw = read_fn(4096)
                    if not raw:
                        break
                    text = decoder.decode(raw, final=False)
                    if text:
                        with buf_lock:
                            sink.append(text)
                            if session_id and tool_id:
                                live_buf.append(text)
                tail = decoder.decode(b"", final=True)
                if tail:
                    with buf_lock:
                        sink.append(tail)
                        if session_id and tool_id:
                            live_buf.append(tail)
            except Exception:
                pass
            finally:
                try:
                    pipe.close()
                except Exception:
                    pass

        def _flush_live() -> None:
            if not session_id or not tool_id:
                return
            with buf_lock:
                if not live_buf:
                    return
                chunk = "".join(live_buf)
                live_buf.clear()
            emit_tool_output(session_id, tool_id, chunk)

        t_out = threading.Thread(target=_drain, args=(process.stdout, stdout_parts), daemon=True)
        t_err = threading.Thread(target=_drain, args=(process.stderr, stderr_parts), daemon=True)
        t_out.start()
        t_err.start()

        async def _join_readers(wait_sec: float = 0.6) -> None:
            await asyncio.to_thread(t_out.join, wait_sec)
            await asyncio.to_thread(t_err.join, wait_sec)
            _flush_live()

        try:
            while True:
                _flush_live()

                if context is not None and context.cancel_event.is_set():
                    logger.info(f"[ToolExecutor] Cancelling subprocess pid={process.pid}")
                    await self._terminate_process(process)
                    await _join_readers(0.5)
                    raise asyncio.CancelledError()

                if tool_id and is_tool_aborted(tool_id):
                    logger.info(f"[ToolExecutor] User aborted terminal tool={tool_id} pid={process.pid}")
                    await self._terminate_process(process)
                    await _join_readers(0.6)
                    with buf_lock:
                        out_text = "".join(stdout_parts)
                        err_text = "".join(stderr_parts)
                    raise ToolUserAbortedError(out_text, err_text)

                if process.poll() is not None:
                    await _join_readers(1.0)
                    with buf_lock:
                        out_text = "".join(stdout_parts)
                        err_text = "".join(stderr_parts)
                    return (process.returncode or 0, out_text, err_text)

                if time.time() - start_time > timeout:
                    await self._terminate_process(process)
                    await _join_readers(0.5)
                    raise asyncio.TimeoutError()

                await asyncio.sleep(0.08)
        except asyncio.CancelledError:
            await self._terminate_process(process)
            raise

    async def _settle_reader(self, reader) -> None:
        """进程被杀后给读取线程一点时间返回，避免线程悬挂"""
        try:
            await asyncio.wait({reader}, timeout=1)
        except Exception:
            pass
        if not reader.done():
            reader.cancel()

    async def _tool_execute_code(
        self,
        code: str,
        language: str = "python",
        context: ToolExecutionContext = None
    ) -> str:
        """执行代码"""
        if not code:
            return "Error: No code provided"
        
        # 破坏性模式扫描（与 execute_shell 校验对齐）
        is_blocked, patterns = scan_code_for_destructive_behavior(code, language)
        if is_blocked:
            patterns_str = "; ".join(patterns)
            logger.warning(f"[ToolExecutor] Code blocked by DestructiveGuard: {patterns_str}")
            # 打包类禁令要给 agent 一条明确的行动指令：不要换一种写法重试，让用户
            # 自己跑。系统破坏类没有这个出口，只说被拦。
            if any(p.startswith("build/packaging") for p in patterns):
                hint = (
                    "Packaging is reserved for the user and the permission system blocks it for the agent. "
                    "Do not retry through another form (argv list, `sh -c`, or a script file): say that the "
                    "build must be run by the user, and stop."
                )
            else:
                hint = (
                    "A destructive system operation was detected and blocked. "
                    "Do not attempt a workaround; state what you tried and stop."
                )
            return f"⛔ [Blocked] {hint}\nmatched: {patterns_str}"
        
        # bash 脚本 → 与 execute_shell 同级全量验证（BashValidator，语法一致）
        if language == "bash":
            from ..bash_validator import BashValidator
            validator = BashValidator(self._current_project_path)
            validator.set_path_whitelist(getattr(self, '_path_whitelist', []))
            report = validator.validate(code)
            if report.blocked:
                logger.warning(f"[ToolExecutor] Bash script blocked: {report.block_reason}")
                return f"Error: blocked by the permission system - {report.block_reason}"
            if report.is_destructive:
                logger.warning(f"[ToolExecutor] Bash script warnings: {report.warnings[:2]}")
        
        import tempfile
        
        temp_file = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', suffix=f'.{language}', delete=False) as f:
                f.write(code)
                temp_file = f.name
            
            if language == "python":
                command = ['python', temp_file]
            else:
                command = [language, temp_file]

            returncode, stdout, stderr = await self._run_subprocess_exec(
                command=command,
                timeout=60,
                context=context,
                cwd=self._current_project_path
            )
            
            if returncode == 0:
                return stdout or "Success (no output)"
            return f"Error: {stderr}"

        except ToolUserAbortedError as aborted:
            return _format_user_abort_message(aborted.stdout, aborted.stderr)
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            return "Error: Execution timed out"
        except Exception as e:
            return f"Error: {str(e)}"
        finally:
            if temp_file and os.path.exists(temp_file):
                try:
                    os.unlink(temp_file)
                except Exception:
                    pass


    async def _tool_powershell(
        self,
        command: str,
        timeout: int = 60000,
        context: ToolExecutionContext = None,
        run_in_background: bool = False,
    ) -> str:
        """执行 PowerShell 命令（支持同步阻塞或后台托管模式）"""
        # The schema drops this tool off Windows. This guard covers the paths that
        # bypass the schema: a replayed history row or a direct RPC call.
        if os.name != "nt":
            return "Error: the powershell tool is Windows-only. Use execute_code(language=\"bash\") on this platform."
        if not command:
            return "Error: No command provided"

        # 破坏性/路径校验（与 execute_shell 的 BashValidator 同级）
        from ..powershell_validator import PowerShellValidator
        ps_validator = PowerShellValidator(self._current_project_path)
        ps_validator.set_path_whitelist(getattr(self, '_path_whitelist', []))
        ps_report = ps_validator.validate(command)
        if ps_report.blocked:
            logger.warning(f"[ToolExecutor] PowerShell BLOCKED: {command[:200]} - {ps_report.block_reason}")
            return f"Error: blocked by the permission system - {ps_report.block_reason}"
        if ps_report.warnings:
            logger.warning(f"[ToolExecutor] PowerShell warnings: {ps_report.warnings[:2]}")

        # 检测 PowerShell 版本
        ps_exe = "pwsh" if self._has_pwsh() else "powershell"

        ps_command = [
            ps_exe,
            "-NoLogo",
            "-NonInteractive",
            "-NoProfile",
            "-Command",
            command
        ]

        if run_in_background:
            return await self._start_background_powershell(command, ps_command, timeout, context)

        timeout_sec = timeout / 1000

        try:
            returncode, stdout_text, stderr_text = await self._run_subprocess_exec(
                command=ps_command,
                timeout=timeout_sec,
                context=context,
                cwd=self._current_project_path
            )

            output = ""
            if stdout_text:
                output += stdout_text
            if stderr_text:
                output += f"\n[Error]: {stderr_text}"

            if returncode != 0:
                output += f"\n[Exit Code]: {returncode}"

            return output.strip() or "Command completed with no output"

        except ToolUserAbortedError as aborted:
            return _format_user_abort_message(aborted.stdout, aborted.stderr)
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            return f"Error: Command timed out after {timeout_sec} seconds"
        except FileNotFoundError:
            return "Error: PowerShell not found"
        except Exception as e:
            return f"Error: {str(e)}"

    async def _start_background_powershell(
        self,
        command: str,
        ps_command: List[str],
        timeout: int,
        context: Optional[ToolExecutionContext],
    ) -> str:
        """Start a long-running PowerShell command under BackgroundProcessManager."""
        mgr = get_background_process_manager()
        session_id = getattr(context, "conversation_uuid", None) if context is not None else None
        tool_id = getattr(context, "current_tool_id", None) if context is not None else None

        try:
            entry = mgr.spawn(
                session_id=session_id,
                argv=ps_command,
                command_display=command,
                cwd=self._current_project_path,
            )
        except FileNotFoundError:
            return "Error: PowerShell not found"
        except Exception as exc:
            return f"Error: Failed to start background process: {exc}"

        def _flush_live() -> None:
            if not session_id or not tool_id:
                return
            delta = strip_ansi(entry.consume_live_delta())
            if delta:
                emit_tool_output(session_id, tool_id, delta)

        startup_wait = min(1.5, max(0.2, float(timeout or 60000) / 1000.0))
        deadline = time.time() + startup_wait

        try:
            while time.time() < deadline:
                _flush_live()
                if context is not None and context.cancel_event.is_set():
                    await asyncio.to_thread(mgr.kill_task_sync, session_id, entry.task_id)
                    mgr.remove(session_id, entry.task_id)
                    raise asyncio.CancelledError()
                if tool_id and is_tool_aborted(tool_id):
                    await asyncio.to_thread(mgr.kill_task_sync, session_id, entry.task_id)
                    _flush_live()
                    out, _ = entry.consume_unread(max_chars=DEFAULT_OUTPUT_MAX_CHARS)
                    mgr.remove(session_id, entry.task_id)
                    return _format_user_abort_message(out, "")
                if not entry.is_running():
                    await asyncio.to_thread(entry.join_reader, 0.4)
                    _flush_live()
                    break
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            await asyncio.to_thread(mgr.kill_task_sync, session_id, entry.task_id)
            mgr.remove(session_id, entry.task_id)
            raise

        _flush_live()
        out, omitted = entry.consume_unread(max_chars=DEFAULT_OUTPUT_MAX_CHARS)
        snap = entry.snapshot()

        prefix = f"...[{omitted} earlier chars truncated]...\n" if omitted > 0 else ""
        rendered = f"{prefix}{out.strip()}" if out.strip() else ""

        if snap["status"] == "exited":
            rc = snap["exit_code"]
            if rc != 0:
                mgr.remove(session_id, entry.task_id)
                return (
                    f"Error: Background process exited immediately (exit_code={rc})\n\n"
                    f"[Output]:\n{rendered or '(no output)'}"
                )
            return (
                f"[Background Process Completed]\n"
                f"task_id: {entry.task_id}\n"
                f"pid: {entry.pid}\n"
                f"exit_code: 0\n\n"
                f"[Output]:\n{rendered or '(no output)'}"
            )

        return (
            f"[Background Process Started]\n"
            f"task_id: {entry.task_id}\n"
            f"pid: {entry.pid}\n"
            f"status: running\n"
            f"cwd: {entry.cwd}\n\n"
            f"[Startup Output]:\n{rendered or '(no output yet)'}\n\n"
            f"Use bg_process(action=\"output\", task_id=\"{entry.task_id}\") to check incremental logs, "
            f"bg_process(action=\"input\", ...) to send stdin, or "
            f"bg_process(action=\"kill\", task_id=\"{entry.task_id}\") to stop it."
        )

    async def _tool_bg_process(
        self,
        action: str = "",
        task_id: str = "",
        input_text: Optional[str] = None,
        wait_ms: int = 0,
        max_chars: int = DEFAULT_OUTPUT_MAX_CHARS,
        newline: bool = True,
        context: Optional[ToolExecutionContext] = None,
    ) -> str:
        """Unified management tool for background processes: list, output, input, kill."""
        act = str(action or "").strip().lower()
        if not act:
            return "Error: 'action' is required (list, output, input, kill)."

        mgr = get_background_process_manager()
        session_id = getattr(context, "conversation_uuid", None) if context is not None else None
        tool_id = getattr(context, "current_tool_id", None) if context is not None else None

        if act == "list":
            items = mgr.list_session(session_id)
            if not items:
                return "No background processes in this session."
            lines = [f"## Background Processes ({len(items)})"]
            for item in items:
                cmd_preview = item["command"].replace("\r", " ").replace("\n", " ")
                if len(cmd_preview) > 100:
                    cmd_preview = cmd_preview[:97] + "..."
                exit_info = (
                    f" exit_code={item['exit_code']}"
                    if item["status"] == "exited"
                    else ""
                )
                lines.append(
                    f"- {item['task_id']} | status={item['status']}{exit_info} | "
                    f"pid={item['pid']} | elapsed={item['elapsed_s']}s | "
                    f"unread={item['unread_chars']} chars | cmd={cmd_preview}"
                )
            return "\n".join(lines)

        tid = str(task_id or "").strip()
        if not tid:
            return f"Error: 'task_id' is required for action='{act}'."

        entry = mgr.get(session_id, tid)
        if entry is None:
            return (
                f"Error: Background task '{tid}' not found in this session. "
                f"Call bg_process(action=\"list\") to view available tasks."
            )

        if act == "output":
            try:
                wait_sec = min(30.0, max(0.0, float(wait_ms or 0) / 1000.0))
            except (TypeError, ValueError):
                wait_sec = 0.0

            if wait_sec > 0:
                deadline = time.time() + wait_sec
                while time.time() < deadline:
                    if context is not None and context.cancel_event.is_set():
                        raise asyncio.CancelledError()
                    if tool_id and is_tool_aborted(tool_id):
                        return "[Interrupted by user] Stopped waiting for background output."
                    slice_sec = min(0.05, max(0.0, deadline - time.time()))
                    if await asyncio.to_thread(entry.wait_activity, slice_sec):
                        break

            if not entry.is_running():
                await asyncio.to_thread(entry.join_reader, 0.25)

            out, omitted = entry.consume_unread(max_chars=max_chars)
            snap = entry.snapshot()
            exit_part = f" | exit_code={snap['exit_code']}" if snap["exit_code"] is not None else ""
            header = (
                f"task_id: {snap['task_id']} | status: {snap['status']}{exit_part} | "
                f"pid: {snap['pid']} | elapsed: {snap['elapsed_s']}s"
            )
            prefix = f"...[{omitted} earlier unread chars omitted]...\n" if omitted > 0 else ""
            body = f"{prefix}{out.strip()}" if out.strip() else "(no new output)"
            return f"{header}\n\n[Incremental Output]:\n{body}"

        if act == "input":
            if input_text is None:
                return "Error: 'input' is required for action='input'."
            try:
                written = await asyncio.to_thread(entry.write_stdin, str(input_text), bool(newline))
            except Exception as exc:
                return f"Error: Failed to write stdin for '{tid}': {exc}"

            await asyncio.sleep(0.15)
            if not entry.is_running():
                await asyncio.to_thread(entry.join_reader, 0.2)
            out, omitted = entry.consume_unread(max_chars=max_chars)
            snap = entry.snapshot()
            exit_part = f" | exit_code={snap['exit_code']}" if snap["exit_code"] is not None else ""
            msg = f"Sent {written} bytes to {tid} (status={snap['status']}{exit_part})."
            if out.strip():
                prefix = f"...[{omitted} earlier unread chars omitted]...\n" if omitted > 0 else ""
                msg += f"\n\n[Output]:\n{prefix}{out.strip()}"
            return msg

        if act == "kill":
            killed_entry = await asyncio.to_thread(mgr.kill_task_sync, session_id, tid)
            if killed_entry is None:
                return f"Error: Background task '{tid}' not found."
            out, omitted = killed_entry.consume_unread(max_chars=max_chars)
            snap = killed_entry.snapshot()
            lines = [
                "[Background Process Terminated]",
                f"task_id: {snap['task_id']}",
                f"pid: {snap['pid']}",
                f"exit_code: {snap['exit_code']}",
                f"elapsed: {snap['elapsed_s']}s",
            ]
            if out.strip():
                prefix = f"...[{omitted} earlier unread chars omitted]...\n" if omitted > 0 else ""
                lines.append(f"\n[Final Output]:\n{prefix}{out.strip()}")
            return "\n".join(lines)

        return f"Error: Unknown bg_process action '{action}'. Valid actions: list, output, input, kill."


    def _has_pwsh(self) -> bool:
        """检查是否安装了 PowerShell 7+"""
        try:
            result = subprocess.run(
                ["pwsh", "-Command", "$PSVersionTable.PSVersion"],
                capture_output=True,
                timeout=5
            )
            return result.returncode == 0
        except:
            return False
