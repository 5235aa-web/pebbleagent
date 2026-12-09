"""
Safe JSON - 安全的 JSON 解析工具

处理 LLM 输出中常见的非法 JSON 转义字符问题。
例如：\w, \s, \d, \b 等正则表达式转义在 JSON 中是非法的。
"""

import json
import re
from typing import Any, Optional, Tuple

# 非法转义字符正则：匹配 \ 后面跟非 JSON 合法转义字符
# JSON 合法转义：\" \\ \/ \b \f \n \r \t \uXXXX
_ILLEGAL_ESCAPE_PATTERN = re.compile(r'\\([^"\\/bfnrtu])')


def _try_parse_json_with_repair(s: str) -> Tuple[bool, Any]:
    """尝试直接解析 JSON，并在失败时修复非法转义字符。"""
    try:
        return True, json.loads(s)
    except json.JSONDecodeError:
        pass

    try:
        fixed = _ILLEGAL_ESCAPE_PATTERN.sub(r'\\\\\1', s)
        return True, json.loads(fixed)
    except json.JSONDecodeError:
        pass

    try:
        fixed = _fix_all_escapes(s)
        return True, json.loads(fixed)
    except json.JSONDecodeError:
        return False, None


def safe_json_loads(s: str, default: Any = None) -> Any:
    """
    安全解析 JSON 字符串，自动修复非法转义字符
    
    Args:
        s: JSON 字符串
        default: 解析失败时的默认返回值，默认为 None
    
    Returns:
        解析后的 Python 对象，或默认值
    
    Examples:
        >>> safe_json_loads('{"pattern": "\\w+"}')  # \w 是非法的 JSON 转义
        {'pattern': '\\w+'}
        
        >>> safe_json_loads('{"valid": "value"}')
        {'valid': 'value'}
    """
    if not isinstance(s, str):
        return s

    ok, parsed = _try_parse_json_with_repair(s)
    if ok:
        return parsed

    # 返回默认值
    if default is not None:
        return default
    return {}


def _fix_all_escapes(s: str) -> str:
    """
    更激进地修复所有可能的非法转义
    
    处理情况：
    - 单反斜杠 + 非法字符 -> 双反斜杠 + 字符
    - 已经是双反斜杠 -> 保持不变
    """
    result = []
    i = 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            next_char = s[i + 1]
            # JSON 合法转义字符
            if next_char in '"\\/bfnrtu':
                # 检查是否是 \uXXXX 格式
                if next_char == 'u' and i + 5 < len(s):
                    # 保持 \uXXXX 不变
                    result.append(s[i:i+6])
                    i += 6
                    continue
                else:
                    result.append(s[i:i+2])
                    i += 2
                    continue
            else:
                # 非法转义，添加额外反斜杠
                result.append('\\\\')
                result.append(next_char)
                i += 2
                continue
        else:
            result.append(s[i])
            i += 1
    
    return ''.join(result)


def safe_json_dumps(obj: Any, ensure_ascii: bool = False, **kwargs) -> str:
    """
    安全序列化 Python 对象为 JSON 字符串
    
    这是 json.dumps 的包装，确保输出是有效的 JSON。
    
    Args:
        obj: Python 对象
        ensure_ascii: 是否转义非 ASCII 字符
        **kwargs: 传递给 json.dumps 的其他参数
    
    Returns:
        JSON 字符串
    """
    return json.dumps(obj, ensure_ascii=ensure_ascii, **kwargs)


def is_valid_json(s: str) -> bool:
    """
    检查字符串是否是有效的 JSON
    
    Args:
        s: 要检查的字符串
    
    Returns:
        是否是有效的 JSON
    """
    if not isinstance(s, str):
        return False
    try:
        json.loads(s)
        return True
    except json.JSONDecodeError:
        # 尝试修复后解析
        try:
            fixed = _ILLEGAL_ESCAPE_PATTERN.sub(r'\\\\\1', s)
            json.loads(fixed)
            return True
        except json.JSONDecodeError:
            return False


def _shrink_json_arguments(parsed: Any, max_chars: int) -> str:
    """将已解析的 JSON 值压缩到 max_chars 以内，并保证输出仍是合法 JSON。"""
    def _dump(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    compact = _dump(parsed)
    if len(compact) <= max_chars:
        return compact

    if isinstance(parsed, dict):
        shrunk: dict = dict(parsed)
        suffix = "...[truncated]"
        # 循环裁剪序列化后最长的字段，优先保留 key 结构与其他短字段（如 path / command）
        for _ in range(len(shrunk) * 3 + 4):
            dumped = _dump(shrunk)
            if len(dumped) <= max_chars:
                with_flag = {**shrunk, "_truncated": True}
                dumped_flagged = _dump(with_flag)
                return dumped_flagged if len(dumped_flagged) <= max_chars else dumped

            excess = len(dumped) - max_chars
            # 找当前占用字符最多的字段
            largest_key = None
            largest_len = 0
            largest_text = ""
            for k, v in shrunk.items():
                text = v if isinstance(v, str) else _dump(v)
                if len(text) > largest_len:
                    largest_len = len(text)
                    largest_key = k
                    largest_text = text

            if largest_key is None or largest_len <= 16:
                break

            target_len = max(0, largest_len - excess - len(suffix) - 8)
            if target_len == 0 and largest_len > 16:
                target_len = max(0, (largest_len // 2) - len(suffix))
            if target_len > 0:
                shrunk[largest_key] = largest_text[:target_len] + suffix
            else:
                shrunk[largest_key] = suffix[:max(1, min(len(suffix), largest_len // 2))]

        dumped = _dump(shrunk)
        if len(dumped) <= max_chars:
            with_flag = {**shrunk, "_truncated": True}
            dumped_flagged = _dump(with_flag)
            return dumped_flagged if len(dumped_flagged) <= max_chars else dumped

    minimal = _dump({"_truncated": True})
    return minimal if len(minimal) <= max_chars else "{}"


def ensure_valid_json_arguments(raw: Any, max_chars: Optional[int] = None) -> str:
    """将 tool_calls[].function.arguments 规范化为严格合法的 JSON 字符串。

    - 若 raw 本身已是合法 JSON 且未超过 max_chars，原样返回，零改动以保持缓存亲和性；
    - 空字符串 / None 规范化为 "{}"；
    - 含非法转义的 JSON 在修复后重新序列化；
    - 超长时在结构层面裁剪字段并重新序列化，不破坏 JSON 语法；
    - 无法解析的残缺字符串包装为合法 JSON 对象（或超出预算时返回 "{}"）。
    """
    if raw is None:
        return "{}"

    if isinstance(raw, str):
        if not raw.strip():
            return "{}"

        # Fast path: 合法 JSON 且不超长时原样保留
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        else:
            if max_chars is None or len(raw) <= max_chars:
                return raw
            return _shrink_json_arguments(parsed, max_chars)

        # 尝试修复非法转义后重新序列化为严格合法 JSON
        ok, repaired = _try_parse_json_with_repair(raw)
        if ok:
            dumped = json.dumps(repaired, ensure_ascii=False)
            if max_chars is None or len(dumped) <= max_chars:
                return dumped
            return _shrink_json_arguments(repaired, max_chars)

        # 彻底无法解析的残缺字符串，安全包装为合法 JSON 对象
        preview_limit = 500 if max_chars is None else max(0, max_chars - 32)
        wrapped = {"_invalid_arguments": raw[:preview_limit]}
        if max_chars is None:
            return json.dumps(wrapped, ensure_ascii=False)
        return _shrink_json_arguments(wrapped, max_chars)

    # 非字符串（如 dict / list）
    try:
        dumped = json.dumps(raw, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"
    if max_chars is not None and len(dumped) > max_chars:
        return _shrink_json_arguments(raw, max_chars)
    return dumped
