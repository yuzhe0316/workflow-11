"""需求看板模板的可执行验收合同。每条需求只认实际执行成功的具名用例。"""

from __future__ import annotations

import re
from hashlib import sha256
from pathlib import PurePosixPath


# 这些断言随项目交付，用户在空目录里也能复跑。时钟取固定值，不依赖执行速度。
API_CASES = '''
    def test_r1_boundary_and_rejection_are_atomic(self):
        for title, priority, acceptance in [
            ("   ", "low", ""), ("界" * 121, "low", ""),
            ("标题", "unknown", ""), ("标题", "low", "验" * 501),
        ]:
            with self.assertRaisesRegex(RequirementError, r".+"):
                self.board.add(title, priority, acceptance)
            self.assertEqual(self.board.list(), [])
        item = self.board.add("  " + "界" * 120 + "  ", "critical", "验" * 500)
        self.assertEqual((item.id, item.title, item.acceptance),
                         ("REQ-001", "界" * 120, "验" * 500))

    def test_r2_filters_leave_storage_unchanged(self):
        self.board.add("第一条", "high")
        self.board.add("第二条", "low")
        self.board.add("第三条", "high")
        self.board.update_status("REQ-002", "done")
        before = [item.to_dict() for item in self.board.list()]
        matched = self.board.list(priority="high")
        self.assertEqual([x.id for x in matched], ["REQ-001", "REQ-003"])
        matched[0].title = "只修改返回值"
        self.assertEqual([x.id for x in self.board.list(status="done")], ["REQ-002"])
        self.assertEqual([item.to_dict() for item in self.board.list()], before)

    def test_r3_transition_clock_and_invalid_writes(self):
        from unittest.mock import patch
        stamps = [f"2026-01-01T00:00:0{i}+00:00" for i in range(3)]
        with patch("reqboard.core._now", side_effect=stamps):
            item = self.board.add("状态流转")
            for i, status in enumerate(["in_progress", "done"], 1):
                saved = self.board.update_status(item.id, status)
                self.assertEqual((saved.created_at, saved.updated_at, saved.status),
                                 (stamps[0], stamps[i], status))
            for key, status in [(item.id, "unknown"), ("REQ-999", "todo")]:
                with self.assertRaises(RequirementError):
                    self.board.update_status(key, status)
                self.assertEqual(self.board.list(), [saved])

    def test_r4_remove_updates_all_buckets(self):
        empty = {"total": 0, "by_status": {"todo": 0, "in_progress": 0, "done": 0},
                 "by_priority": {"low": 0, "medium": 0, "high": 0, "critical": 0}}
        self.assertEqual(self.board.stats(), empty)
        first = self.board.add("高优待办", "high")
        second = self.board.add("一般需求")
        updated = self.board.update_status(second.id, "in_progress")
        self.assertEqual(self.board.remove(first.id), first)
        self.assertEqual(self.board.stats(), {
            "total": 1, "by_status": {"todo": 0, "in_progress": 1, "done": 0},
            "by_priority": {"low": 0, "medium": 1, "high": 0, "critical": 0},
        })
        self.assertEqual(self.board.remove(second.id), updated)
        self.assertEqual(self.board.stats(), empty)
'''

E2E_CASES = '''
    def test_cli_mixed_status_and_priority(self):
        def invoke(*args):
            code, out, err = self.call(list(args))
            self.assertEqual((code, err), (0, ""))
            return json.loads(out)

        for label, priority in [("一", "high"), ("二", "low"), ("三", "high")]:
            invoke("add", label, "--priority", priority)
        invoke("done", "REQ-001")
        result = invoke("list", "--status", "todo", "--priority", "high")
        self.assertEqual([x["id"] for x in result], ["REQ-003"])
        self.assertEqual(invoke("stats"), {
            "total": 3, "by_status": {"todo": 2, "in_progress": 0, "done": 1},
            "by_priority": {"low": 1, "medium": 0, "high": 2, "critical": 0},
        })
'''


def extend_suite(source, extra):
    before, marker, after = source.partition('if __name__ == "__main__":')
    if not marker:
        raise ValueError("模板测试文件缺少入口")
    return before.rstrip() + "\n" + extra + "\n\n" + marker + after


UNIT = {
    "R1": ("add_assigns_sequence_and_defaults", "reject_blank_or_too_long_title", "reject_unknown_priority_and_acceptance_limit"),
    "R2": ("filter_by_status_and_priority", "data_survives_reopen"),
    "R3": ("update_status_and_reject_unknown_status",),
    "R4": ("stats_and_remove",),
}
API = {
    "R1": ("add_returns_complete_contract", "storage_file_is_created"),
    "R2": ("list_returns_stable_sorted_items",),
    "R3": ("update_status_contract", "unknown_requirement_raises"),
    "R4": ("stats_contract", "unknown_requirement_raises"),
}
E2E = {rid: ("cli_lifecycle_persists_between_invocations",) for rid in UNIT}
E2E["R1"] += ("cli_error_path",)
E2E["R3"] += ("cli_error_path",)
REWORK = {"R2": ("combined_status_and_priority_filter",), "R3": ("repeated_done_is_idempotent",)}
EXTRA = {
    "api_test": {
        "R1": ("r1_boundary_and_rejection_are_atomic",),
        "R2": ("r2_filters_leave_storage_unchanged",),
        "R3": ("r3_transition_clock_and_invalid_writes",),
        "R4": ("r4_remove_updates_all_buckets",),
    },
    "e2e_test": {rid: ("cli_mixed_status_and_priority",) for rid in ("R2", "R4")},
}
SUITES = {
    "coding": ("test_core", UNIT), "api_test": ("test_api", API),
    "e2e_test": ("test_e2e", E2E), "review": ("test_rework", REWORK),
}


def cases(state, node=None):
    """升级前已完成编码的运行仍使用原测试合同。"""
    result = {rid: [] for rid in UNIT}
    for stage, (module, mapping) in SUITES.items():
        if node and node != stage:
            continue
        extra = EXTRA.get(stage, {}) if state.get("business_version") else {}
        for rid, methods in mapping.items():
            result[rid].extend(f"{module}.test_{key}" for key in methods + extra.get(rid, ()))
    return {rid: names for rid, names in result.items() if names}


def successful_tests(output):
    # unittest -v 在被跳过、预期失败或空套件时也可能退出 0，逐个检查完整的成功行。
    return {f"{module}.{name}" for name, module in re.findall(
        r"^(test_\w+) \((test_\w+)\.[\w.]+\) \.\.\. ok\s*$", output, re.MULTILINE
    )}


def check_cases(engine, state, node, result):
    passed = successful_tests(result["output"])
    mapping = cases(state, None if node == "review" else node)
    titles = {r["id"]: r["title"] for r in state["spec"]["requirements"]}
    for rid, names in mapping.items():
        missing = sorted(set(names) - passed)
        detail = ("未通过或未执行 · " + "、".join(missing)) if missing else "、".join(names)
        label = f"{rid} · {titles.get(rid, '需求缺失')}"
        engine._check(state, node, f"evidence_{rid}", label, rid in titles and not missing, detail)
    return all(set(names) <= passed for names in mapping.values())


def trace(matrix, state, events, cold):
    """避免所有需求共享全部检查、全部文件，按最新通过的具名检查绑定。"""
    contract = cases(state)
    latest = {(check["node"], check["key"]): check for check in state["checks"]}
    for row in matrix["requirements"]:
        rid = row["id"]
        names = contract.get(rid, [])
        evidence = [latest.get((node, "evidence_" + rid)) for node in SUITES]
        # 旧版节点没有具名检查，仍须从本次冷启中取得全部具名证据。
        current = [item for item in evidence if item]
        adequate = len(current) == len(SUITES) if state.get("business_version") else True
        if current:
            row["checks"] = [{key: item[key] for key in ("id", "node", "key")} for item in current]
        ids = {check["id"] for check in row["checks"]}
        row["events"] = [
            {key: event.get(key) for key in ("seq", "id", "type", "node")} for event in events
            if event.get("type") == "gate.checked" and any(
                item.get("id") in ids for item in (event.get("details") or {}).get("checks", [])
            )
        ]
        row["test_cases"] = names
        row["tests"] = sorted({f"tests/{name.split('.')[0]}.py" for name in names})
        row["artifacts"] = [a for a in row["artifacts"] if not a["path"].startswith("solution/tests/")
                            or a["path"].removeprefix("solution/") in row["tests"]]
        row["verified"] = bool(row["verified"] and adequate and names and row["events"]
                               and all(check["passed"] for check in current)
                               and set(names) <= set(cold.get("cases", [])))
    matrix["summary"]["verified"] = sum(row["verified"] for row in matrix["requirements"])
    return matrix


def manifest_matches(archive):
    """在解包执行前核对每个文件及清单的双向覆盖，拒绝重复名称。"""
    names = archive.namelist()
    if len(names) != len(set(names)) or "MANIFEST.sha256" not in names:
        return False
    entries = set()
    for line in archive.read("MANIFEST.sha256").decode("utf8").splitlines():
        digest, _, name = line.partition("  ")
        path = PurePosixPath(name)
        if (name in entries or name not in names or not name.startswith(("solution/", "artifacts/"))
                or path.as_posix() != name or ".." in path.parts or "\\" in name or ":" in name
                or sha256(archive.read(name)).hexdigest() != digest):
            return False
        entries.add(name)
    return bool(entries and entries == set(names) - {"MANIFEST.sha256"})
