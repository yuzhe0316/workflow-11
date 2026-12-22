"""Bounded, single-turn reference material. Never resolve client-supplied paths."""
import base64
import re
import struct
import zlib

MAX_BINARY = 4 * 1024 * 1024
MAX_BODY = 6 * 1024 * 1024
MAX_TEXT = 12_000


def decode(data):
    if not isinstance(data, str) or not data or len(data) > (MAX_BINARY + 2) // 3 * 4:
        raise ValueError("文件为空或超过 4 MB。")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError("附件编码无效，请重新选择。") from None
    if not raw or len(raw) > MAX_BINARY:
        raise ValueError("文件为空或超过 4 MB。")
    return raw


def document(data):
    from .attachment_text import extract_docx
    return {"text": extract_docx(decode(data.get("data")))}


def _png(raw):
    # The UI converts screenshots and JPEGs to bounded, metadata-free canvas PNGs.
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("无法识别截图，请重新选择 PNG 或 JPEG 文件。")
    pos = 8
    pixels = False
    while pos + 12 <= len(raw):
        length, kind = struct.unpack_from(">I4s", raw, pos)
        end = pos + 8 + length
        if end + 4 > len(raw) or zlib.crc32(raw[pos+4:end]) != struct.unpack_from(">I", raw, end)[0]:
            break
        if pos == 8:
            if kind != b"IHDR" or length != 13:
                break
            w, h = struct.unpack_from(">II", raw, pos+8)
            if not (1 <= w <= 2048 and 1 <= h <= 2048):
                raise ValueError("截图尺寸超出限制，请重新选择。")
        elif kind == b"IDAT":
            pixels |= length > 0
        elif kind == b"IEND":
            if not length and pixels and end+4 == len(raw):
                return
            break
        elif kind not in (b"sRGB", b"pHYs", b"gAMA", b"cHRM", b"PLTE", b"tRNS"):
            break
        pos = end+4
    raise ValueError("截图内容不完整或格式不受支持。")


def prepare(items, service):
    if not isinstance(items, list) or len(items) > 6:
        raise ValueError("每条消息最多添加 6 份资料。")
    references, images, labels = [], [], []
    chars = size = 0
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip() or len(name) > 180 or not name.isprintable() or re.search(r"[/\\]", name):
            raise ValueError("请检查附件名称，不能包含路径。")
        kind = item.get("kind")
        if kind == "image":
            if service != "@codex":
                raise ValueError("发送截图需要选择原生 Codex，或移除截图。")
            raw = decode(item.get("data"))
            size += len(raw)
            if len(images) >= 2 or size > MAX_BINARY:
                raise ValueError("每轮最多 2 张截图，处理后合计不超过 4 MB。")
            _png(raw)
            images.append(dict(name=name, mime="image/png", data=item["data"]))
        elif kind in ("text", "artifact"):
            text = item.get("text")
            if not isinstance(text, str) or not text.strip() or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", text):
                raise ValueError("附件正文为空或含不可读字符。")
            chars += len(text)
            if chars > MAX_TEXT:
                raise ValueError("本轮引用正文合计不能超过 12000 字，请减少资料或摘录重点。")
            references.append(dict(name=name, text=text, kind=kind))
        else:
            raise ValueError("不支持此类参考资料。")
        labels.append({"kind": kind, "name": name})
    return references, images, labels
