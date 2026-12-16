"""内容寻址：规范化 JSON 与 SHA-256。

演示文稿第 7 / 10 页要求：

* 对规范化 JSON 计算 SHA-256；
* 键排序；
* 使用紧凑 UTF-8 编码。

这里只提供纯函数，不读写任何状态，便于计划修订、R1 基线、设计基线和
候选产物共用同一套摘要口径。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """返回键排序、紧凑分隔符、UTF-8 友好的 JSON 文本。"""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_value(value: Any) -> str:
    """对任意可 JSON 序列化的值计算内容摘要。"""

    return sha256_text(canonical_json(value))


def content_ref(prefix: str, value: Any, length: int = 16) -> str:
    """生成带前缀的短内容引用，例如 ``cand-3f2a...``。"""

    return f"{prefix}-{sha256_value(value)[:length]}"
