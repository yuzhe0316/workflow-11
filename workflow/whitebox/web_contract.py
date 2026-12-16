"""Static checks for a body fragment and host-owned single-file assembly."""
from base64 import b64encode
from hashlib import sha256
from html.parser import HTMLParser
import re


class Markup(HTMLParser):
    # Tag-like examples inside text controls are not live elements.
    CDATA_CONTENT_ELEMENTS = ("script", "style", "title", "textarea", "iframe", "xmp", "noembed", "noframes")
    blocked = {"script", "style", "link", "meta", "iframe", "object", "embed", "base", "html",
               "body", "head", "title", "plaintext", "xmp", "noembed", "noframes"}
    void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
            "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.ids = set()
        self.seen = set()
        self.errors = set()
        self.inert = []

    def handle_starttag(self, tag, attrs):
        if tag in self.blocked:
            self.errors.add("页面片段包含不允许的标签：" + tag)
        if any(k.startswith("on") or k in ("srcdoc", "action", "formaction") for k, _ in attrs):
            self.errors.add("事件绑定必须放在 app.js")
        fields = dict(attrs)
        if tag in ("template", "noscript") or (tag not in self.void and
                                               ("hidden" in fields or tag in self.inert)):
            self.inert.append(tag)
        names = [v for k, v in attrs if k == "id"]
        if not names:
            return
        if len(names) != 1 or not names[0] or names[0] in self.seen:
            self.errors.add("页面元素编号为空或重复")
            return
        name = names[0]
        self.seen.add(name)
        if not self.inert and tag not in self.blocked and "hidden" not in fields and not (
                tag == "input" and (fields.get("type") or "").lower() == "hidden"):
            self.ids.add(name)

    def handle_endtag(self, tag):
        if self.inert and self.inert[-1] == tag:
            self.inert.pop()


def inspect_markup(spec, markup):
    parser = Markup()
    parser.feed(markup)
    parser.close()
    missing = [r for r in spec["requirements"] if r["element"] not in parser.ids]
    issues = sorted(parser.errors)
    report = {"ids": sorted(parser.ids), "missing_ids": [r["element"] for r in missing],
              "violations": issues}
    if missing or issues:
        messages = ["页面缺少约定的元素：" + ", ".join(report["missing_ids"])] if missing else []
        issue = "。".join(messages + issues)
        report.update(summary=issue, issue=issue, file="markup")
    else:
        report["summary"] = f"{len(spec['requirements'])} 个需求入口齐全，元素编号无重复"
    return report


def wants_single_file(spec):
    """Use the frozen deliverable format, not instructions inside generated HTML."""
    for req in spec["requirements"]:
        for field in ("title", "acceptance"):
            for clause in re.split(r"[。；;\n]", req.get(field, "")):
                if re.search(r"(?:无需|不必|不要|不要求|禁止|不能|避免).{0,8}(?:单文件|单个|内联)", clause):
                    continue
                if re.search(r"单文件|单个\s*(?:index\.)?html|single[- ]file\s+html", clause, re.I):
                    return True
    return False


def embedded_assets(files, policy):
    """Only allow the two reviewed assets, pinned to the exact browser text."""
    blocks = {}
    for role, tag, directive in (("style", "style", "style-src"), ("logic", "script", "script-src")):
        source = files[role].replace("\r\n", "\n").replace("\r", "\n")
        if re.search(rf"</{tag}(?=[\s/>])", source, re.I):
            raise ValueError(f"单文件模式下 {role} 中不能包含未转义的 </{tag}>")
        digest = b64encode(sha256(source.encode()).digest()).decode("ascii")
        policy = policy.replace(f"{directive} 'self'", f"{directive} 'sha256-{digest}'")
        blocks[role] = f"<{tag}>{source}</{tag}>"
    return policy, blocks["style"], blocks["logic"]
