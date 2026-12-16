"""Offline checks for the Agent directory. No installed tools are invoked."""

import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.agent_catalog import CATALOG


def verify():
    assert Counter(item["category"] for item in CATALOG) == {
        "native": 9, "terminal": 41, "acp": 13, "cloud": 11, "office": 10,
    }
    items = {item["id"]: item for item in CATALOG}
    assert len(items) == len(CATALOG), "Duplicate Agent identifier"
    assert len({item["name"].casefold() for item in CATALOG}) == len(CATALOG)
    for key, item in items.items():
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key), key
        assert item["name"].strip() and item["summary"].strip(), key
        url = urlsplit(item["url"])
        assert url.scheme == "https" and url.hostname and url.username is None, key
        command = item["command"]
        if command:
            assert item["category"] in {"native", "terminal"}, key
            assert re.fullmatch(r"[a-z0-9-]+(?: [a-z0-9-]+)*", command), key
        elif item["category"] in {"native", "terminal"}:
            assert key == "zcode", key

    assert {k: v["command"] for k, v in items.items() if v["category"] == "native"} == {
        "claude": "claude", "codex": "codex", "pi": "pi", "opencode": "opencode",
        "gemini": "gemini", "cursor": "cursor-agent", "antigravity": "agy",
        "kimi": "kimi", "hermes": "hermes",
    }
    assert items["command-code"]["command"] == "cmdc"  # Avoid the Windows shell alias.
    assert items["rovo-dev"]["command"] == "acli rovodev run"
    assert items["glm-agent"]["category"] == "acp"
    assert items["figma-make"]["category"] == "cloud"
    assert items["youmind"]["category"] == "office"
    assets = Path(__file__).resolve().parents[1] / "frontend"
    svg = (assets / "agent-icons.svg").read_text(encoding="utf8")
    sprite = ElementTree.fromstring(svg)
    symbols = {el.attrib["id"]: el for el in sprite}
    assert len(symbols) == len(sprite) and set(symbols) <= items.keys()
    assert all(item["id"] in symbols for item in CATALOG if item["category"] == "native")
    source = (assets / "agent-access.js").read_text(encoding="utf8")
    manifest = re.search(r"const marks=new Set\('([ a-z0-9-]+)'", source)
    assert manifest and set(manifest[1].split()) == set(symbols)
    for key in ("codex", "claude", "gemini", "antigravity", "kimi"):
        colors = {value.lower() for el in symbols[key].iter() for value in el.attrib.values()
                  if re.fullmatch(r"#[a-fA-F0-9]{6}", value)}
        assert any(len({c[1:3], c[3:5], c[5:7]}) > 1 for c in colors), key
    print(f"OK: {len(symbols)} local brand marks and native Agent color variants")
    print(f"OK: {len(items)} unique Agents in five categories, links and command boundaries")


if __name__ == "__main__":
    verify()
