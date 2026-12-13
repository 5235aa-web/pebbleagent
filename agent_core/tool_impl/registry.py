"""Declarative tool dispatch table.

Each entry maps a tool name to its handler. Adding a tool means adding one
row here and one handler method in the matching domain module.
"""

from typing import Any, Callable, Dict

ToolHandler = Callable[[Any, Dict[str, Any], Any], Any]

TOOL_HANDLERS: Dict[str, ToolHandler] = {
    "clarify": lambda self, args, context: self._tool_clarify(args.get('questions', []), args.get('question_id')),
    "browser_download": lambda self, args, context: self._tool_browser_download(args.get('url', ''), args.get('filename', '')),
    "delete_file": lambda self, args, context: self._tool_delete_file(args.get('path', ''), args.get('recursive', False)),
    "edit_file": lambda self, args, context: self._tool_edit_file(file_path=args.get('file_path', ''), old_string=args.get('old_string', ''), new_string=args.get('new_string', ''), replace_all=args.get('replace_all', False), search_block=args.get('search_block', ''), replace_block=args.get('replace_block', ''), edits=args.get('edits')),
    "execute_code": lambda self, args, context: self._tool_execute_code(args.get('code', ''), args.get('language', 'python'), context),
    "experience_write": lambda self, args, context: self._tool_experience_write(args.get('statement', ''), args.get('kind', 'preference'), args.get('rationale', ''), args.get('scope', 'project'), args.get('keywords'), context),
    "fetch_url": lambda self, args, context: self._tool_fetch_url(args.get('url', ''), args.get('mode', 'auto'), args.get('timeout', 30)),
    "browser": lambda self, args, context: self._tool_browser(action=args.get('action', ''), params=args.get('params'), raw_args=args, context=context),
    "git_diff": lambda self, args, context: self._tool_git_diff(args.get('repo_path', '.'), args.get('target')),
    "git_log": lambda self, args, context: self._tool_git_log(args.get('repo_path', '.'), args.get('count', 10)),
    "git_status": lambda self, args, context: self._tool_git_status(args.get('repo_path', '.')),
    "glob": lambda self, args, context: self._tool_glob(pattern=args.get('pattern', ''), path=args.get('path')),
    "grep": lambda self, args, context: self._tool_grep(pattern=args.get('pattern', ''), path=args.get('path'), glob_pattern=args.get('glob'), output_mode=args.get('output_mode', 'files_with_matches'), case_insensitive=args.get('-i', False), show_line_numbers=args.get('-n', True), after_context=args.get('-A'), before_context=args.get('-B'), context=args.get('-C'), file_type=args.get('type'), head_limit=args.get('head_limit', 250), fixed_strings=args.get('fixed_strings', False), include_hidden=args.get('include_hidden', False), no_ignore=args.get('no_ignore', False), multiline=args.get('multiline', False)),
    "list_skills": lambda self, args, context: self._tool_list_skills(),
    "load_skill": lambda self, args, context: self._tool_load_skill(args.get('name', '')),
    "ls": lambda self, args, context: self._tool_ls(path=args.get('path', ''), ignore=args.get('ignore', [])),
    "lsp": lambda self, args, context: self._tool_lsp(action=args.get('action', ''), file_path=args.get('file_path', ''), line=args.get('line', 0), character=args.get('character', 0), query=args.get('query', ''), severity=args.get('severity', 'all')),
    "move_file": lambda self, args, context: self._tool_move_file(args.get('source', ''), args.get('destination', '')),
    "powershell": lambda self, args, context: self._tool_powershell(args.get('command', ''), args.get('timeout', 60000), context, run_in_background=bool(args.get('run_in_background', False))),
    "bg_process": lambda self, args, context: self._tool_bg_process(action=args.get('action', ''), task_id=args.get('task_id', ''), input_text=args.get('input'), wait_ms=args.get('wait_ms', 0), max_chars=args.get('max_chars', 16000), newline=(True if args.get('newline') is None else bool(args.get('newline'))), context=context),
    "read_file": lambda self, args, context: self._tool_read_file(args.get('file_path', ''), args.get('start_line'), args.get('end_line'), show_line_numbers=args.get('show_line_numbers', True), context=context),
    "subagent": lambda self, args, context: self._tool_subagent(agent=args.get('agent', 'explore'), task=args.get('task', ''), context=context),
    "todo_write": lambda self, args, context: self._tool_todo_write(args.get('todos', [])),
    "write_file": lambda self, args, context: self._tool_write_file(args.get('file_path', ''), args.get('content', ''), args.get('mode', 'write')),
}
