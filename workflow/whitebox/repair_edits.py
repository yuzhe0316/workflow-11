"""Apply a model's literal edits to one immutable input. No paths, regex or fuzzy matching."""


def apply_edits(source, edits, max_chars):
    if not isinstance(edits, list) or not 1 <= len(edits) <= 64:
        raise ValueError("局部返修需要 1 至 64 处替换")
    spans = []
    size = len(source)
    for index, edit in enumerate(edits, 1):
        if not isinstance(edit, dict) or set(edit) != {"before", "after"}:
            raise ValueError(f"第 {index} 处返修必须只含 before 和 after")
        before, after = edit["before"], edit["after"]
        if (not isinstance(before, str) or not before.strip() or not isinstance(after, str)
                or "\0" in after or len(before) > max_chars or len(after) > max_chars):
            raise ValueError(f"第 {index} 处返修文本无效")
        start = source.find(before)
        if start < 0 or source.find(before, start + 1) != -1:
            raise ValueError(f"第 {index} 处原文缺失或不唯一，已保留上一版")
        spans.append((start, start + len(before), after))
        size += len(after) - len(before)
    if not 0 < size <= max_chars:
        raise ValueError("局部返修结果为空或超过文件长度限制")
    parts, cursor = [], 0
    for start, end, replacement in sorted(spans):
        if start < cursor:
            raise ValueError("返修片段互相重叠，已保留上一版")
        parts.extend((source[cursor:start], replacement))
        cursor = end
    parts.append(source[cursor:])
    return "".join(parts)


def same_source(before, after):
    """Line ending conversion alone is not a fix."""
    return before.replace("\r\n", "\n") == after.replace("\r\n", "\n")
