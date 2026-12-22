"""Read only the main Word document part, without following package relationships."""
from io import BytesIO
from xml.parsers import expat
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

from .chat_attachments import MAX_BINARY, MAX_TEXT


_MAX_XML = 8 * 1024 * 1024
_PART = "word/document.xml"
_WORD = {"http://schemas.openxmlformats.org/wordprocessingml/2006/main",
         "http://purl.oclc.org/ooxml/wordprocessingml/main"}


class _DocumentError(ValueError):
    """Validation messages safe to display in the composer."""


def _read_part(raw):
    with ZipFile(BytesIO(raw)) as archive:
        if len(archive.infolist()) > 2048:
            raise _DocumentError("Word 文档内的文件过多，请精简后重新添加。")
        parts = [entry for entry in archive.infolist() if entry.filename == _PART]
        if len(parts) != 1 or parts[0].orig_filename != _PART:
            raise _DocumentError("未找到唯一的 Word 正文，请另存为 .docx 文件。")
        entry = parts[0]
        if entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
            raise _DocumentError("请使用未加密、标准压缩的 .docx 文件。")
        if entry.file_size > _MAX_XML:
            raise _DocumentError("Word 正文解压后超过 8 MB，请拆分文档。")
        with archive.open(entry) as stream:
            xml = stream.read(_MAX_XML + 1)
        if len(xml) != entry.file_size:
            raise _DocumentError("Word 正文数据不完整，请检查文件。")
        return xml


def _body_text(xml):
    # Stream text runs to avoid building a tree for every Word formatting element.
    parser = expat.ParserCreate(namespace_separator=" ")
    stack, chunks = [], []
    count = length = 0

    def reject_dtd(*_):
        raise _DocumentError("不支持含 DTD 声明的 Word 文档，请另存为标准 .docx 文件。")

    def append(value):
        nonlocal length
        length += len(value)
        # Reserve one extra character for the final paragraph or table terminator.
        if length > MAX_TEXT + 1:
            raise _DocumentError(f"Word 正文超过 {MAX_TEXT} 个字符，请拆分文档后再添加。")
        chunks.append(value)

    def start(name, _attrs):
        nonlocal count
        count += 1
        if count > 200_000 or len(stack) >= 128:
            raise _DocumentError("Word 文档结构过于复杂，请复制正文或精简后再添加。")
        namespace, _, local = name.rpartition(" ")
        tag = local if namespace in _WORD else ""
        # Exclude headers, tracked deletions, hidden drawing fallbacks and field instructions.
        if ((not stack and tag != "document") or (len(stack) == 1 and tag != "body")
                or (stack and stack[-1] is None) or tag in ("del", "moveFrom", "drawing", "pict")):
            tag = None
        stack.append(tag)
        if tag == "tab":
            append("\t")
        elif tag in ("br", "cr"):
            append("\n")

    def end(_name):
        tag = stack.pop()
        if tag == "p":
            append("\n")
        elif tag == "tc" and chunks and chunks[-1] == "\n":
            chunks[-1] = "\t"
        elif tag == "tr" and chunks and chunks[-1] == "\t":
            chunks[-1] = "\n"

    def text(value):
        if stack and stack[-1] == "t":
            append(value)

    parser.StartDoctypeDeclHandler = reject_dtd
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    parser.Parse(xml, True)
    content = "".join(chunks).removesuffix("\n")
    if len(content) > MAX_TEXT:
        raise _DocumentError(f"Word 正文超过 {MAX_TEXT} 个字符，请拆分文档后再添加。")
    if not content.strip():
        raise _DocumentError("没有找到可读取的正文或表格文字，图片请单独添加。")
    return content


def extract_docx(raw: bytes) -> str:
    """Extract paragraphs in reading order, with tabs between cells and newlines between rows."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BINARY:
        raise ValueError("Word 文件为空或超过 4 MB，请检查文件大小。")
    try:
        return _body_text(_read_part(raw))
    except _DocumentError:
        raise
    except (BadZipFile, EOFError, LookupError, OSError, RuntimeError, ValueError, expat.ExpatError, zlib.error):
        raise ValueError("无法读取 Word 正文，请检查文件是否损坏、加密或格式不正确。") from None
