"""Offline checks for the conversation's DOCX reader, including malformed input."""
from base64 import b64encode
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.attachment_text import extract_docx
from workflow.chat_attachments import document
from workflow.report import WORD, word_report


def xml(body, namespace=WORD):
    return f'<w:document xmlns:w="{namespace}"><w:body>{body}</w:body></w:document>'


def pack(content, *, name="word/document.xml"):
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        archive.writestr(name, content)
        archive.writestr("word/header1.xml", xml("<w:p><w:r><w:t>页眉</w:t></w:r></w:p>"))
        archive.writestr("word/_rels/document.xml.rels", '<Relationship TargetMode="External"/>')
    return out.getvalue()


def paragraph(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


class DocxTests(unittest.TestCase):
    def test_report_round_trip(self):
        raw = word_report(dict(title="预约规范", version=1, id="demo", node="A", node_label="提交",
                               idea="一个窗口\n重复请求只能生成一笔订单", artifacts=[]))
        text = document({"data": b64encode(raw).decode("ascii")})["text"]
        self.assertIn("一个窗口\n重复请求只能生成一笔订单", text)
        self.assertTrue(text.startswith("预约规范\n"))

    def test_reading_order(self):
        body = ('<w:p><w:r><w:t>甲</w:t><w:tab/><w:t>乙</w:t><w:br/></w:r>'
                '<w:hyperlink><w:r><w:t>丙 &amp; 丁</w:t></w:r></w:hyperlink>'
                '<w:del><w:r><w:t>旧内容</w:t></w:r></w:del></w:p>'
                '<w:tbl><w:tr><w:tc>'+paragraph("序号")+'</w:tc><w:tc>'+paragraph("状态")+
                '</w:tc></w:tr><w:tr><w:tc>'+paragraph("1")+'</w:tc><w:tc>'+paragraph("通过")+
                '</w:tc></w:tr></w:tbl>'+paragraph("结束"))
        for ns in (WORD, "http://purl.oclc.org/ooxml/wordprocessingml/main"):
            raw = pack(xml(body, ns))
            with patch("builtins.open", side_effect=AssertionError("unexpected file read")), \
                    patch("socket.socket", side_effect=AssertionError("unexpected connection")):
                self.assertEqual(extract_docx(raw), "甲\t乙\n丙 & 丁\n序号\t状态\n1\t通过\n结束")

    def test_limits(self):
        exact = "字" * 12000
        self.assertEqual(extract_docx(pack(xml(paragraph(exact)))), exact)
        with self.assertRaisesRegex(ValueError, "12000"):
            extract_docx(pack(xml(paragraph(exact+"字"))))
        with self.assertRaisesRegex(ValueError, "4 MB"):
            extract_docx(b"0" * (4*1024*1024+1))
        with self.assertRaisesRegex(ValueError, "解压后"):
            extract_docx(pack(xml(" " * (8*1024*1024))))
        with self.assertRaisesRegex(ValueError, "结构"):
            extract_docx(pack(xml("<w:p>"*130 + "</w:p>"*130)))

    def test_unreadable(self):
        for raw in (b"", b"bad", pack("<w:bad>"), pack(xml("<w:p/>")), pack(xml(paragraph("x")), name="other.xml")):
            with self.subTest(length=len(raw)), self.assertRaisesRegex(ValueError, "[一-龥]"):
                extract_docx(raw)

    def test_dtd(self):
        content = '<!DOCTYPE x [<!ENTITY ref SYSTEM "file:///example">]>'+xml(paragraph("&ref;"))
        for encoding in ("utf-8", "utf-16"):
            with self.assertRaisesRegex(ValueError, "DTD"):
                extract_docx(pack(content.encode(encoding)))


if __name__ == "__main__":
    unittest.main()
