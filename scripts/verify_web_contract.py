"""Offline WB07 checks for references, labels, inert content and repair inputs."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.whitebox.custom import check_dom
from workflow.whitebox.web_contract import inspect_markup


SPEC = {"requirements": [{"element": "price"}]}


def inspect(markup):
    return inspect_markup(SPEC, markup)


def verify():
    # Forward references, legacy anchors and hidden help text are valid static targets.
    page = """
        <label for="price">金额</label>
        <a href="#%E4%BB%B7%E6%A0%BC">价格</a><a href="#help">帮助</a>
        <input id="price" aria-describedby="hint error" aria-controls="panel">
        <a name="help"></a><section id="价格"></section>
        <span id="hint"></span><span id="error" hidden></span><div hidden id="panel"></div>
        <a href="#top"></a><a href="#"></a><a href="#/route"></a><a href="#!route"></a>
        <a href="https://example.com/#external"></a><a href="#:~:text=price"></a>
        <template><label for="late">金额</label><a href="#late"></a></template>
        <label for="custom">金额</label><price-input id="custom"></price-input>
    """
    report = inspect(page)
    assert not report["warnings"] and "issue" not in report, report
    assert "panel" not in report["ids"] and "error" not in report["ids"]

    dynamic = """
        <input id="price" aria-describedby="help missing" aria-controls="panel">
        <div id="help"></div><a href="#late"></a><a href="#late"></a>
        <label for="field">说明</label><template><input id="field"></template>
    """
    report = check_dom(SPEC, {"markup": dynamic, "style": "input{}"})
    assert len(report["warnings"]) == 4 and not report["violations"], report
    for target in ("missing", "panel", "late", "field"):
        assert any("#" + target in w for w in report["warnings"]), report

    for malformed in ('<div id="price"></div>', '<input type="hidden" id="other">',
                      '<input id="two words">', '<span id="x" id="y"></span>',
                      '<label for=""></label>', '<button onclick="run()"></button>'):
        report = inspect('<input id="price"><label for="other"></label>' + malformed)
        assert report.get("file") == "markup" and report["violations"], report
    report = inspect('<label for="price">金额</label><span id="price">12</span>')
    assert "label for" in report["issue"] and "price" in report["issue"], report
    for markup in ('<template><input id="price"></template>', '<div hidden><input id="price"></div>',
                   '<textarea><input id="price"></textarea>', '<input id="price" type="hidden">'):
        assert inspect(markup)["missing_ids"] == ["price"], markup


if __name__ == "__main__":
    verify()
    print("PASS WB07 references, labels, duplicate IDs, hidden targets and dynamic DOM warnings")
