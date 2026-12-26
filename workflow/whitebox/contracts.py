"""Replayable node receipts and versioned, per-requirement evidence.

The database is the trusted run journal. Digests detect inconsistent snapshots
and stale evidence; they are not signatures against an administrator.
"""
from hashlib import sha256
import json
from zipfile import BadZipFile, ZipFile

from ..architecture import SPLIT
from . import nodes


class EvidenceError(ValueError):
    """The handoff is blocked. Keep the last good artifacts available."""


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(raw.encode("utf8")).hexdigest()


def _layers(state, stage):
    """These are the only points at which the five contracts can be frozen."""
    if stage == "intake":
        scope = {k: state.get(k) for k in ("id", "source_id", "idea", "revision", "variant", "intake", "architecture")}
        if state.get("iteration_schema"):
            scope.update(parent=state.get("budget_parent"), replan=state.get("replan"),
                         previous_requirements=state.get("_prior_requirements"),
                         baseline=state.get("baseline"), regressions=state.get("_base_probes"))
        if "experience" in state:
            scope["experience"] = state["experience"]
        if "storage_schema" in state:
            scope["storage_schema"] = state["storage_schema"]
        yield "project", "项目契约", 1, scope
    elif stage == "spec":
        spec = state["spec"]
        reqs = spec["requirements"]
        yield "requirements", "需求契约", len(reqs), [reqs,state.get("impact")] if state.get("replan") else reqs
        design = {k: v for k, v in spec.items() if k != "requirements"}
        yield "architecture", "架构契约", len(spec.get("api") or []) or 1, [state.get("architecture"), design]
    elif stage == "planning":
        yield "tasks", "任务契约", len(state["work_plan"]), [state["plan"], state["work_plan"]]
    elif stage == "design_review":
        review = state.get("design_review")
        if not review:
            raise EvidenceError("未保存编码前的设计检查与验收约束")
        criteria = {r["id"]: r["acceptance"] for r in state["spec"]["requirements"]}
        constraints = [criteria, review]
        if state.get("iteration_schema") and state.get("preflight") is not None:
            constraints.append(state["preflight"])
        yield "acceptance", "验收契约", len(criteria), constraints


def _context(state, stage):
    # A custom design adds consensus after the original proposals are signed.
    if stage == "meeting":
        meeting = state.get("meeting") or {}
        return [meeting.get("proposals", meeting), state.get("research")]
    if stage == "spec":
        return state.get("meeting")
    if stage in ("coding", "api_test", "e2e_test"):
        key = {"coding": "coding", "api_test": "api", "e2e_test": "e2e"}[stage]
        report = state.get("test_summary", {}).get(key)
        if stage == "e2e_test":
            return [report, state.get("cases"), state.get("browser_plan")]
        return report
    if stage == "review":
        return [state.get("review"), state.get("defects"), state.get("review_hash"),
                state.get("test_summary", {}).get("full")]
    if stage == "release":
        return state["package"]["sha256"]
    return None


def _trace(state, receipt, stage, codes, files):
    if stage == "spec":
        receipt["trace"] = [dict(id=r["id"], title=r["title"], acceptance=r["acceptance"],
                                 tasks=[], evidence=[]) for r in state["spec"]["requirements"]]
    if stage == "planning":
        for row in receipt["trace"]:
            row["tasks"] = [t["id"] for t in state["work_plan"] if row["id"] in t["requirement_ids"]]
            if state["variant"] in SPLIT and state["spec"].get("reference_links"):
                row["reference_ids"] = [link["source_id"] for link in state["spec"]["reference_links"]
                                        if link["requirement"] == row["id"] and link["disposition"] != "reject"]
    if stage not in ("coding", "api_test", "e2e_test", "review", "release"):
        return
    by_id = {}
    if state["variant"] in SPLIT and stage in ("api_test", "e2e_test"):
        report = state["test_summary"]["api" if stage == "api_test" else "e2e"]
        by_id = report.get("evidence_by_id", {})
    for row in receipt["trace"]:
        rid = row["id"]
        names = by_id.get(rid, [])
        checks = [c["id"] for c in codes if names or c["key"] in ("dom_" + rid, "evidence_" + rid)]
        if checks:
            row["evidence"].append(dict(node=stage, checks=checks, assertions=names,
                                        artifacts=[a["id"] for a in files if a["kind"] in ("test", "review")],
                                        revision=receipt["revision"]))
        for proof in row["evidence"]:
            proof["current"] = proof["revision"] == receipt["revision"]


def _input(state, receipt, node):
    return digest([state["id"], state["idea"], state["variant"], state.get("revision"),
                   node["id"], node["depends_on"], receipt["chain"]])


def _record(state, node, receipt, sources, origin):
    stage = node["id"]
    files = [a for a in state["artifacts"] if a["node"] == stage]
    ids = (node.get("proof") or {}).get("output_ids")
    # Keep failed attempts in the history digest. Only show the successful
    # attempt as evidence, even where the earlier attempt wrote another file.
    active = [a for a in files if ids is None or a["id"] in ids]
    checks = node["checks"]
    journal = {c["id"]: c for c in state["checks"]}
    if not checks or not all(c.get("passed") is True and c["node"] == stage and journal.get(c["id"]) == c
                             for c in checks):
        raise EvidenceError(f"{node['code']} 缺少本节点的通过记录")
    for key, label, count, data in _layers(state, stage):
        receipt["layers"].append(dict(key=key, label=label, node=stage, count=count,
                                      artifacts=[a["id"] for a in active], origin=origin, sha256=digest(data)))
    for a in files:
        path = a["path"]
        if path.startswith("solution/") and (a["kind"] == "code" or path.endswith(".py")):
            test = path.startswith("solution/tests/") or path == "solution/backend/checks.py"
            if test and path in sources and sources[path]["sha256"] != a["sha256"]:
                from .appointment_proof import preserves_suite
                if (stage != "coding" or path != "solution/backend/checks.py" or
                        not preserves_suite(state, sources[path]["sha256"], a["sha256"])):
                    raise EvidenceError("禁止返修时改写已冻结的测试 · " + path)
            sources[path] = {key: a[key] for key in ("id", "path", "sha256")}
    revision = digest({k: v["sha256"] for k, v in sources.items()}) if sources else None
    agents = [(r["id"], r.get("actor_id"), r["role"]) for r in state.get("agent_runs", [])
              if r["node"] == stage and r["status"] == "completed"]
    inputs = _input(state, receipt, node)
    registered = [(a["id"], a["path"], a["sha256"], a["kind"]) for a in files]
    outputs = digest([registered, ids, checks, agents])
    consistent = digest([inputs, outputs, receipt["layers"], _context(state, stage), revision])
    receipt.update(chain=consistent, revision=revision, sealed_node=stage, sources=list(sources.values()))
    _trace(state, receipt, stage, checks, active)
    return dict(input=inputs, output=outputs, consistency=consistent, origin=origin, revision=revision)


def _replay(state, node, *, verified_prefix=False):
    """Rebuild from completed stages only. A failed repair may have a new draft."""
    receipt = dict(version=1, layers=[], trace=[], chain=None, sources=[], revision=None, package_sha256=None)
    sources = {}
    previous = state.get("contracts")
    prefix = nodes.NODE_IDS[:nodes.NODE_IDS.index(node["id"])]
    catalog = {n["id"]: n for n in state["nodes"]}
    for key in prefix:
        prior = catalog[key]
        proof = prior.get("proof") or {}
        signed = proof.get("contract")
        if prior["status"] != "completed" or (proof and not proof.get("passed")):
            raise EvidenceError(f"{prior['code']} 上游验收尚未完成")
        if not signed and previous:
            raise EvidenceError(f"{prior['code']} 上游交接凭据缺失")
        origin = signed["origin"] if signed else "inherited" if prior.get("inherited_from") else "legacy"
        current = _record(state, prior, receipt, sources, origin)
        if signed and signed != current:
            raise EvidenceError(f"{prior['code']} 的约束、检查或已登记版本发生变化，请恢复原件或建立新迭代")
        if not signed:
            # Restored or inherited runs have no original receipt. Label the
            # reconstructed checkpoint without fabricating a fresh test run.
            prior.setdefault("proof", {}).update(contract=current, passed=True)
    if previous and receipt != previous and not verified_prefix:
        # A shutdown between gate.checked and node.completed may leave the
        # receipt for the just-interrupted attempt ahead of the cursor.
        if not (node.get("attempt", 0) > 1 and previous.get("sealed_node") == node["id"]):
            raise EvidenceError("契约链与上游交接记录不一致")
    elif not previous and any((catalog[k].get("proof") or {}).get("contract", {}).get("origin") == "current"
                              for k in prefix):
        raise EvidenceError("已签发的契约链缺失")
    return receipt, sources


def _match(root, path, expected):
    try:
        data = json.loads((root / "artifacts" / path).read_bytes())
    except (OSError, ValueError):
        raise EvidenceError("缺少完整的结构化契约 · " + path) from None
    if digest(data) != digest(expected):
        raise EvidenceError("已落盘的契约与运行记录不一致 · " + path)


def sealed_history(state, root):
    """Read-only replay for admitting a past result. No commands, test runs or new receipts."""
    package = state.get("package") or {}
    book = state.get("contracts") or {}
    if (state["status"] != "completed" or package.get("verified") is not True or
            book.get("package_sha256") != package.get("sha256") or
            book.get("sealed_node") != "release" or len(book.get("layers", [])) != 5 or
            [n["id"] for n in state["nodes"]] != list(nodes.NODE_IDS)):
        return False
    replay = dict(version=1, layers=[], trace=[], chain=None, sources=[], revision=None, package_sha256=None)
    sources = {}
    for n in state["nodes"]:
        proof = n.get("proof") or {}
        signed = proof.get("contract") or {}
        allowed = ("current","inherited") if n["id"] in nodes.NODE_IDS[:3] else ("current",)
        if n["status"] != "completed" or proof.get("passed") is not True or signed.get("origin") not in allowed:
            return False
        if n["id"] == "release":
            _check_delivery(state, replay, root)
            replay["package_sha256"] = package["sha256"]
        if signed != _record(state, n, replay, sources, signed["origin"]):
            return False
    return replay == book


def accept_input(state, node, root):
    receipt, _ = _replay(state, node)
    state["contracts"] = receipt
    node["proof"]["contract"] = dict(input=_input(state, receipt, node))
    if node["id"] in nodes.NODE_IDS[4:]:
        _match(root, "plan.json", state["plan"])
    if state.get("iteration_schema") and node["id"] in nodes.NODE_IDS[5:]:
        if state.get("preflight") is not None:
            _match(root, "preflight.json", state["preflight"])
        if state.get("baseline"):
            original = state.get("_base_sources") or {}
            if {k:sha256(v.encode()).hexdigest() for k,v in original.items()} != state["baseline"]["files"]:
                raise EvidenceError("上版源码与变更基线不一致，已停止派发。")
    if node["id"] in nodes.NODE_IDS[6:]:
        _check_sources(state)


def _check_sources(state):
    """Do not review one set of model outputs and release another from disk."""
    if state["variant"] in SPLIT and state.get("storage_schema"):
        from .split import sources
    elif state["variant"] == "custom":
        from .custom import sources
    else:
        return
    latest = {a["path"]: a for a in state["artifacts"]}
    for name, text in sources(state).items():
        item = latest.get("solution/" + name)
        if not item or sha256(text.encode("utf8")).hexdigest() != item["sha256"]:
            raise EvidenceError("运行中的源码与登记文件不一致 · " + name)


def _check_delivery(state, receipt, root):
    package = state["package"]
    path = root / package["path"]
    if (not path.resolve().is_relative_to(root.resolve()) or not path.is_file()
            or sha256(path.read_bytes()).hexdigest() != package["sha256"]):
        raise EvidenceError("交付包与封存版本不一致")
    try:
        with ZipFile(path) as archive:
            recorded = json.loads(archive.read("artifacts/quality.json"))["contracts"]
            matrix = json.loads(archive.read("artifacts/traceability.json"))["requirements"]
            # The packager excludes the post-seal receipt to avoid self-reference.
            files = {a["path"]: a for a in state["artifacts"]
                     if a["path"] not in ("artifacts/10-release-report.md", "artifacts/10-manifest.sha256",
                                          "artifacts/release.json")}
            entries = archive.namelist()
            if len(entries) != len(set(entries)) or set(entries) != set(files) | {"MANIFEST.sha256"}:
                raise EvidenceError("封存文件清单与登记内容不一致")
            for name, item in files.items():
                data = archive.read(name)
                if not item.get("byte_exact"):
                    data = data.replace(b"\r\n", b"\n")
                if sha256(data).hexdigest() != item["sha256"]:
                    raise EvidenceError("交付文件与验收依据版本不一致 · " + name)
    except EvidenceError:
        raise
    except (BadZipFile, KeyError, OSError, ValueError):
        raise EvidenceError("交付包缺少可核验的契约或追溯记录") from None
    if recorded != receipt or len(receipt["layers"]) != 5:
        raise EvidenceError("交付包中的五层契约与复核版本不一致")
    by_id = {row["id"]: row for row in matrix}
    if len(matrix) != len(by_id) or set(by_id) != {r["id"] for r in receipt["trace"]}:
        raise EvidenceError("交付包与冻结需求不能逐项对应")
    passed = {c["id"] for c in state["checks"] if c["passed"]}
    signed = state["nodes"][-2]["proof"]["contract"]["origin"] == "current"
    for item in receipt["trace"]:
        row = by_id[item["id"]]
        ids = {c["id"] if isinstance(c, dict) else c for c in row.get("checks", [])}
        current = {check for e in item["evidence"] if e["current"] for check in e["checks"]}
        if (row.get("acceptance") != item["acceptance"] or set(row.get("tasks", [])) != set(item["tasks"])
                or row.get("reference_ids") != item.get("reference_ids")
                or row.get("verified") is not True or not ids or not ids <= passed
                or (signed and not current) or not current <= ids):
            raise EvidenceError(f"{row['id']} 缺少任务、检查或验收依据")


def accept_output(state, node, root):
    receipt, sources = _replay(state, node)
    if _input(state, receipt, node) != node["proof"]["contract"]["input"]:
        raise EvidenceError("节点执行期间上游输入已改变")
    stage = node["id"]
    if stage in nodes.NODE_IDS[5:]:
        _check_sources(state)
    if stage == "spec":
        _match(root, "spec.json", state["spec"])
    elif stage == "planning":
        _match(root, "plan.json", state["plan"])
    elif stage == "release":
        _check_delivery(state, receipt, root)
        receipt["package_sha256"] = state["package"]["sha256"]
    proof = _record(state, node, receipt, sources, "current")
    node["proof"]["contract"] = proof
    state["contracts"] = receipt
