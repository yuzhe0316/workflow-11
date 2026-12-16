"""需求讨论八阶段状态机、R1 基线、设计契约与设计基线。

演示文稿第 3–8 页的规则集中在这里：

* INTAKE → DIVERGE → CLUSTER → CRITIQUE → EVALUATE →
  PROPOSAL_REVIEW → HUMAN_CONFIRMATION → COMPLETED；
* 四个角色在 DIVERGE 独立生成观点，CRITIQUE 才共享结构化黑板；
* 开放异议由**原提出者**复核，立场须为 Agree 或 Conditional 并给出理由；
* EVALUATE 先看开放异议是否清零，再看有条件收敛公式；
* 四角色签核后发布 R1，随后冻结设计基线，二者都用规范化 JSON 的 SHA-256。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .canonical import sha256_value
from .contracts import (
    DISCUSSION_STAGES,
    ROLE_LABELS,
    ROLES,
    demo_spec,
    normalize_claim,
    normalize_critique,
    normalize_design_contract,
    normalize_requirements,
    normalize_review,
    normalize_r1,
    normalize_signoffs,
)
from .errors import ContractError

MAX_ROUNDS = 3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# ------------------------------------------------------------------ 基线


def publish_r1(requirements: Any, signoffs: Any, revision: int = 1) -> dict:
    """发布 R1 需求基线：四角色签核、每条需求有编号与验收条件。"""

    requirements = normalize_requirements(requirements)
    signoffs = normalize_signoffs(signoffs)
    disagree = [item["role"] for item in signoffs if item["stance"] == "Disagree"]
    if disagree:
        raise ContractError(f"存在不同意签核，不能发布 R1：{', '.join(disagree)}")
    content = {
        "revision": revision,
        "requirements": requirements,
        "signoffs": signoffs,
    }
    digest = sha256_value(content)
    baseline = normalize_r1({
        **content,
        "r1_sha256": digest,
        "published_at": _now(),
    })
    return baseline


def freeze_design(r1: dict, design: Any, revision: int = 1,
                  parent_baseline_id: str | None = None) -> dict:
    """冻结设计基线，绑定当前 R1 摘要并记录修订链。"""

    r1 = normalize_r1(r1)
    design = normalize_design_contract(design)
    content = {
        "r1_sha256": r1["r1_sha256"],
        "revision": revision,
        "parent_baseline_id": parent_baseline_id,
        "design": design,
    }
    digest = sha256_value(content)
    return {
        "sha256": digest,
        "revision": revision,
        "parent_baseline_id": parent_baseline_id,
        "r1_sha256": r1["r1_sha256"],
        "design": design,
        "frozen_at": _now(),
    }


def structural_review(design: Any, requirements: list[dict]) -> dict:
    """机器结构审查：需求覆盖、引用有效性、字段边界、错误码与响应体。"""

    design = normalize_design_contract(design)
    requirements = normalize_requirements(requirements)
    findings = []
    op_ids = {operation["op_id"] for operation in design["operations"]}
    error_ids = set(design["errors"])

    for requirement in requirements:
        if not requirement["design_refs"]:
            findings.append({
                "id": f"DR.COVERAGE.{requirement['req_id']}",
                "blocking": True,
                "message": f"需求 {requirement['req_id']} 没有映射到设计操作。",
                "evidence": requirement["req_id"],
            })
        for design_ref in requirement["design_refs"]:
            if design_ref not in op_ids:
                findings.append({
                    "id": f"DR.REF.{requirement['req_id']}.{design_ref}",
                    "blocking": True,
                    "message": f"需求引用了不存在的设计操作 {design_ref}。",
                    "evidence": requirement["req_id"],
                })

    for operation in design["operations"]:
        for code in operation["errors"]:
            if code not in error_ids:
                findings.append({
                    "id": f"DR.ERROR.{operation['op_id']}.{code}",
                    "blocking": True,
                    "message": f"操作 {operation['op_id']} 引用未登记错误码 {code}。",
                    "evidence": code,
                })

    for key, bound in design["field_bounds"].items():
        if bound["type"] not in ("string", "number", "integer", "boolean",
                                 "string[]", "object"):
            findings.append({
                "id": f"DR.BOUNDS.{key}",
                "blocking": True,
                "message": f"字段 {key} 的类型不在允许范围内。",
                "evidence": bound["type"],
            })
        if bound["type"] in ("string", "string[]") and bound.get("max") is None:
            findings.append({
                "id": f"DR.BOUNDS.MAX.{key}",
                "blocking": False,
                "message": f"字符串字段 {key} 未声明最大长度。",
                "evidence": key,
            })

    envelope = design["response_envelope"]
    for key in ("ok", "data", "error"):
        if key not in envelope:
            findings.append({
                "id": f"DR.ENVELOPE.{key}",
                "blocking": True,
                "message": f"统一响应体缺少 {key} 字段。",
                "evidence": ", ".join(sorted(envelope)),
            })

    referenced_ops = {
        ref for requirement in requirements for ref in requirement["design_refs"]
    }
    for op_id in sorted(op_ids - referenced_ops):
        findings.append({
            "id": f"DR.ORPHAN.{op_id}",
            "blocking": False,
            "message": f"设计操作 {op_id} 没有被任何需求引用。",
            "evidence": op_id,
        })

    blocking = [item["id"] for item in findings if item["blocking"]]
    return {
        "passed": not blocking,
        "findings": findings,
        "blocking": blocking,
        "content_sha256": sha256_value(design),
        "reviewed_at": _now(),
    }


def semantic_review(design: dict, reviews: list[dict]) -> dict:
    """模型语义复审：四角色结论必须绑定被审内容摘要。"""

    design = normalize_design_contract(design)
    digest = sha256_value(design)
    normalized = []
    seen = set()
    for raw in reviews:
        review = normalize_review(raw, reviewed_sha256=digest)
        if review["role"] in seen:
            raise ContractError(f"角色 {review['role']} 重复复审。")
        seen.add(review["role"])
        normalized.append(review)
    missing = set(ROLES) - seen
    if missing:
        raise ContractError(f"缺少角色复审：{', '.join(sorted(missing))}")
    rejected = [item for item in normalized if item["verdict"] == "reject"]
    return {
        "passed": not rejected,
        "reviews": normalized,
        "reviewed_sha256": digest,
        "blocking": [item["role"] for item in rejected],
        "reviewed_at": _now(),
    }


# ------------------------------------------------------------------ 讨论控制器


class DiscussionController:
    def __init__(self, idea: str, run_id: str = "discussion-demo"):
        self.state: dict[str, Any] = {
            "run_id": run_id,
            "idea": idea,
            "stage": "INTAKE",
            "round": 0,
            "brief": None,
            "claims": [],
            "clusters": [],
            "objections": [],
            "stance_rounds": [],
            "consensus_history": [],
            "proposal": None,
            "r1": None,
            "design": None,
            "structural_review": None,
            "semantic_review": None,
            "design_baseline": None,
            "messages": [],
            "stages": [],
            "transitions": [],
            "created_at": _now(),
        }
        self._claim_seq = 0
        self._objection_seq = 0
        self._message_seq = 0
        self._decision_seq = 0

    # ---------------------------------------------------------- 状态辅助

    def _stage(self, stage: str, summary: str, **details) -> None:
        self.state["stage"] = stage
        self.state["stages"].append({
            "stage": stage,
            "status": "completed",
            "summary": summary,
            "at": _now(),
            **details,
        })

    def _transition(self, source: str, target: str, reason: str) -> None:
        self.state["transitions"].append({
            "from": source,
            "to": target,
            "reason": reason,
            "at": _now(),
        })

    def _next_objection_id(self) -> str:
        self._objection_seq += 1
        return f"O{self._objection_seq:03d}"

    def _next_decision_id(self) -> str:
        self._decision_seq += 1
        return f"D{self._decision_seq:03d}"

    # ---------------------------------------------------------- 阶段边界消息

    def queue_message(self, content: str, role: str = "host") -> dict:
        content = (content or "").strip()
        if not content:
            raise ContractError("用户插话不能为空。")
        self._message_seq += 1
        message = {
            "message_id": f"M{self._message_seq:03d}",
            "role": role,
            "content": content,
            "status": "queued",
            "created_at": _now(),
            "consumed_at": None,
            "applied_to": None,
        }
        self.state["messages"].append(message)
        return message

    def _consume_messages(self, stage: str) -> list[dict]:
        consumed = []
        for message in self.state["messages"]:
            if message["status"] != "queued":
                continue
            message["status"] = "applied"
            message["consumed_at"] = _now()
            message["applied_to"] = stage
            consumed.append(message)
        return consumed

    # ---------------------------------------------------------- 八阶段

    def intake(self) -> dict:
        brief = {
            "summary": "为校园二手交易做一个可追溯的小程序闭环。",
            "goals": [
                "支持发布、检索、下单和举报的完整主路径。",
                "每个关键状态变化都能按事件回放。",
                "先交付本地可演示版本，支付与线下交付列入试做验证。",
            ],
            "constraints": [
                "单机 SQLite，不引入外部服务。",
                "所有接口使用统一响应体和稳定错误码。",
            ],
            "assumptions": [
                "买家与卖家都是已登录的校园用户。",
                "本期不接支付渠道，只登记订单状态。",
            ],
            "messages": self._consume_messages("INTAKE"),
        }
        self.state["brief"] = brief
        self._stage("INTAKE", "界定问题：形成目标、约束与假设。",
                    brief=brief)
        self._transition("INTAKE", "DIVERGE", "问题边界已明确")
        return brief

    def diverge(self, claims: list[dict] | None = None) -> list[dict]:
        payloads = claims or _demo_claims()
        normalized = []
        for raw in payloads:
            self._claim_seq += 1
            raw = dict(raw)
            raw["claim_id"] = f"C{self._claim_seq:03d}"
            normalized.append(normalize_claim(raw))
        if {claim["role"] for claim in normalized} != set(ROLES):
            raise ContractError("独立发散必须覆盖四个角色。")
        self.state["claims"] = normalized
        self._consume_messages("DIVERGE")
        self._stage("DIVERGE", "四个角色独立生成观点，观点编号由服务端绑定。",
                    claim_ids=[claim["claim_id"] for claim in normalized])
        self._transition("DIVERGE", "CLUSTER", "四份独立观点已写入黑板")
        return normalized

    def cluster(self) -> list[dict]:
        clusters = []
        for index, role in enumerate(ROLES, start=1):
            claim_ids = [claim["claim_id"] for claim in self.state["claims"]
                         if claim["role"] == role]
            clusters.append({
                "cluster_id": f"CL-{index}",
                "role": role,
                "role_label": ROLE_LABELS[role],
                "claim_ids": claim_ids,
                "theme": _demo_cluster_theme(role),
            })
        self.state["clusters"] = clusters
        self._stage("CLUSTER", "按角色归组，保留原观点与出处。",
                    clusters=clusters)
        self._transition("CLUSTER", "CRITIQUE", "观点已归组")
        return clusters

    # ---------------------------------------------------------- 质询与复核

    def critique(self, payloads: list[dict]) -> dict:
        if len(payloads) != len(ROLES):
            raise ContractError("批判阶段需要四个角色各返回一个结果。")
        if not self.state["round"]:
            self.state["round"] = 1
        if {raw.get("role") for raw in payloads} != set(ROLES):
            raise ContractError("批判阶段必须覆盖四个角色。")
        claim_ids = [claim["claim_id"] for claim in self.state["claims"]]
        open_ids = [item["objection_id"] for item in self.state["objections"]
                    if item["open"]]
        normalized = {}
        for raw in payloads:
            item = normalize_critique(raw, claim_ids, open_ids)
            role = item["role"]
            if role in normalized:
                raise ContractError(f"角色 {role} 重复提交批判。")
            normalized[role] = item

        # 先处理新增异议，再处理复核；同一轮的处置按输入顺序登记。
        new_objections = []
        for role in ROLES:
            item = normalized[role]
            for objection in item["objections"]:
                objection_id = self._next_objection_id()
                stored = {
                    "objection_id": objection_id,
                    "role": role,
                    "target_id": objection["target_id"],
                    "category": objection["category"],
                    "severity": objection["severity"],
                    "content": objection["content"],
                    "evidence": objection["evidence"],
                    "open": bool(objection["open"]),
                    "round": self.state["round"] or 1,
                    "resolution": None,
                }
                self.state["objections"].append(stored)
                new_objections.append(stored)

        resolved = []
        for role in ROLES:
            item = normalized[role]
            if item["resolved_ids"]:
                if item["stance"]["stance"] not in ("Agree", "Conditional"):
                    raise ContractError(
                        f"角色 {role} 要处置异议，立场必须是 Agree 或 Conditional。")
            for objection_id in item["resolved_ids"]:
                stored = next((entry for entry in self.state["objections"]
                               if entry["objection_id"] == objection_id), None)
                if stored is None or not stored["open"]:
                    raise ContractError(f"异议 {objection_id} 不在开放列表中。")
                if stored["role"] != role:
                    raise ContractError(
                        f"异议 {objection_id} 只能由原提出者 {stored['role']} 复核。")
                reason = item["resolution_reasons"][objection_id]
                stored["open"] = False
                stored["resolution"] = {
                    "decision_id": self._next_decision_id(),
                    "reviewer": role,
                    "stance": item["stance"]["stance"],
                    "reason": reason,
                    "round": self.state["round"] or 1,
                }
                resolved.append({
                    "objection_id": objection_id,
                    "decision_id": stored["resolution"]["decision_id"],
                    "reviewer": role,
                    "reason": reason,
                })

        stances = {
            role: normalized[role]["stance"] for role in ROLES
        }
        open_after = [entry["objection_id"] for entry in self.state["objections"]
                      if entry["open"]]
        round_number = self.state["round"] or 1
        self.state["stance_rounds"].append({
            "round": round_number,
            "stances": stances,
            "open_after": len(open_after),
            "open_ids": open_after,
            "new_objections": [item["objection_id"] for item in new_objections],
            "resolved": resolved,
        })
        self._consume_messages(f"CRITIQUE#{round_number}")
        self._stage(
            "CRITIQUE",
            f"第 {round_number} 轮质询：新增 {len(new_objections)} 条异议，"
            f"复核关闭 {len(resolved)} 条。",
            round=round_number,
            new_objections=[item["objection_id"] for item in new_objections],
            resolved=resolved,
            stances=stances,
        )
        return {
            "round": round_number,
            "new_objections": new_objections,
            "resolved": resolved,
            "stances": stances,
            "open_objections": open_after,
        }

    # ---------------------------------------------------------- 共识判断

    def consensus(self) -> dict:
        open_objections = [item for item in self.state["objections"] if item["open"]]
        high_open = [item for item in open_objections
                     if item["severity"] == "high"]
        stance_round = (self.state["stance_rounds"][-1]
                        if self.state["stance_rounds"] else None)
        covered = set((stance_round or {}).get("stances", {}))
        stances = (stance_round or {}).get("stances", {})
        all_agree = (covered == set(ROLES)
                     and all(item["stance"] in ("Agree", "Conditional")
                             for item in stances.values()))
        rounds = self.state["round"]
        previous_open = 0
        if len(self.state["stance_rounds"]) >= 2:
            previous_open = self.state["stance_rounds"][-2]["open_after"]
        resolved_this_round = len((stance_round or {}).get("resolved") or [])
        threshold = max(previous_open * 0.5, 2)
        normal = not open_objections and all_agree
        conditional = (
            not normal
            and rounds >= 2
            and previous_open > 0
            and len(open_objections) <= threshold
            and resolved_this_round > 0
            and not high_open
            and all_agree
        )
        if normal:
            evidence = (f"open=0; stances=4/4 Agree|Conditional; "
                        f"rounds={rounds}")
        elif conditional:
            evidence = (
                f"open={len(open_objections)} <= max({previous_open}×0.5, 2)="
                f"{threshold:g}; resolved={resolved_this_round}; high=0; "
                f"stances=4/4 Agree|Conditional; rounds={rounds}"
            )
        else:
            evidence = (
                f"open={len(open_objections)}; high={len(high_open)}; "
                f"resolved={resolved_this_round}; previous_open={previous_open}; "
                f"stances={'4/4' if all_agree else f'{len(covered)}/4'}"
            )
        return {
            "passed": normal or conditional,
            "normal": normal,
            "conditional": conditional,
            "open_objections": [item["objection_id"] for item in open_objections],
            "high_open": [item["objection_id"] for item in high_open],
            "rounds": rounds,
            "previous_open": previous_open,
            "resolved_this_round": resolved_this_round,
            "threshold": threshold,
            "stances": stances,
            "evidence": evidence,
        }

    def evaluate(self) -> dict:
        evaluation = self.consensus()
        evaluation["round"] = self.state["round"]
        self.state["consensus_history"].append(evaluation)
        self._stage("EVALUATE", "共识判断：" + evaluation["evidence"],
                    passed=evaluation["passed"],
                    conditional=evaluation["conditional"],
                    evidence=evaluation["evidence"])
        if evaluation["passed"]:
            self._transition("EVALUATE", "PROPOSAL_REVIEW",
                             "开放异议清零或有条件收敛")
        else:
            if self.state["round"] >= MAX_ROUNDS:
                raise ContractError("达到讨论轮次上限，仍未收敛。")
            self.state["round"] += 1
            self._transition("EVALUATE", "CRITIQUE",
                             "仍有开放异议，进入下一轮质询")
        return evaluation

    # ---------------------------------------------------------- 方案审阅

    def proposal_review(self) -> dict:
        groups = []
        for objection in self.state["objections"]:
            handling = "defer" if objection["category"] == "tradeoff" else "adopt"
            groups.append({
                "objection_id": objection["objection_id"],
                "target_id": objection["target_id"],
                "category": objection["category"],
                "severity": objection["severity"],
                "handling": handling,
                "summary": objection["content"],
                "check": _demo_check(objection["objection_id"]),
                "decision_id": (objection.get("resolution") or {}).get("decision_id"),
            })
        content = {
            "summary": "统一方案：先交付发布、检索、下单留痕与举报下架闭环。",
            "groups": groups,
            "verification": [
                "订单状态 CREATED→RESERVED 写入事件。",
                "举报后商品进入 REVIEW，管理员复核后下架。",
                "SQLite 并发写入由单元测试覆盖。",
            ],
        }
        proposal_sha256 = sha256_value(content)
        reviews = []
        for role in ROLES:
            reviews.append(normalize_review({
                "role": role,
                "reviewed_sha256": proposal_sha256,
                "verdict": "conditional",
                "reason": _demo_proposal_reason(role),
            }, reviewed_sha256=proposal_sha256))
        rejected = [item for item in reviews if item["verdict"] == "reject"]
        proposal = {
            **content,
            "proposal_id": f"P-{proposal_sha256[:12]}",
            "proposal_sha256": proposal_sha256,
            "reviews": reviews,
            "accepted": not rejected,
            "reviewed_at": _now(),
        }
        self.state["proposal"] = proposal
        self._stage("PROPOSAL_REVIEW", "四角色复核统一方案，条件均已给出验证步骤。",
                    proposal_id=proposal["proposal_id"],
                    proposal_sha256=proposal_sha256,
                    reviews=reviews)
        if rejected:
            raise ContractError("方案审阅被拒绝，需要有界修订。")
        self._transition("PROPOSAL_REVIEW", "HUMAN_CONFIRMATION",
                         "方案审阅通过")
        return proposal

    # ---------------------------------------------------------- 人工确认与基线

    def human_confirmation(self, signoffs: list[dict] | None = None) -> dict:
        requirements = demo_spec()["requirements"]
        signoffs = signoffs or _demo_signoffs()
        baseline = publish_r1(requirements, signoffs)
        self.state["r1"] = baseline
        self._stage("HUMAN_CONFIRMATION",
                    "四角色签核并发布 R1 需求基线。",
                    r1_sha256=baseline["r1_sha256"],
                    requirements=len(baseline["requirements"]),
                    signoffs=baseline["signoffs"])
        self._transition("HUMAN_CONFIRMATION", "COMPLETED",
                         "R1 已发布，进入设计基线冻结")
        return baseline

    def complete(self) -> dict:
        r1 = self.state["r1"]
        if r1 is None:
            raise ContractError("发布 R1 之前不能冻结设计基线。")
        design = normalize_design_contract(demo_spec()["design"])
        review = structural_review(design, r1["requirements"])
        design_sha256 = sha256_value(design)
        semantic = semantic_review(design, [
            {
                "role": role,
                "reviewed_sha256": design_sha256,
                "verdict": "conditional",
                "reason": _demo_semantic_reason(role),
            }
            for role in ROLES
        ])
        baseline = freeze_design(r1, design, revision=1)
        self.state["design"] = design
        self.state["structural_review"] = review
        self.state["semantic_review"] = semantic
        self.state["design_baseline"] = baseline
        self._stage(
            "COMPLETED",
            "发布 R1 并冻结设计基线；结构审查与语义复审均绑定内容摘要。",
            r1_sha256=r1["r1_sha256"],
            design_sha256=baseline["sha256"],
            structural_passed=review["passed"],
            semantic_passed=semantic["passed"],
        )
        return baseline

    # ---------------------------------------------------------- 完整演示

    def run_demo(self) -> dict:
        self.intake()
        self.queue_message("本期必须支持举报与下架。", role="host")
        self.diverge()
        self.cluster()
        self.critique(_demo_critique_round_one())
        first = self.evaluate()
        if first["passed"]:
            raise ContractError("演示第一轮不应直接收敛。")
        self.critique(_demo_critique_round_two())
        second = self.evaluate()
        if not second["passed"]:
            raise ContractError("演示第二轮应有条件收敛。")
        self.proposal_review()
        self.human_confirmation()
        self.complete()
        self.state["completed_at"] = _now()
        return self.state


# ------------------------------------------------------------------ 演示数据


def _demo_claims() -> list[dict]:
    return [
        {
            "role": "product",
            "claim": "先交付发布与检索闭环，下单只做状态留痕。",
            "reason": "课堂演示要覆盖主路径，但不把支付和物流拉进来。",
            "evidence": "原型中的校园二手交易流程",
            "assumptions": ["卖家愿意自行完成线下交付"],
            "impact": "决定第一版范围与任务图大小",
        },
        {
            "role": "user",
            "claim": "学生更关心交易安全与举报处置，而不是功能数量。",
            "reason": "没有处置机制时，平台只是信息墙。",
            "evidence": "用户访谈摘要（模拟）",
            "assumptions": ["举报需要管理员复核"],
            "impact": "影响验收条件与人工升级路径",
        },
        {
            "role": "architect",
            "claim": "单仓一体化加 SQLite 足够支撑本地演示，先不接支付。",
            "reason": "减少外部依赖，所有状态变化可写入事件表。",
            "evidence": "本地部署约束",
            "assumptions": ["并发写入量很小"],
            "impact": "锁定技术选型与非功能约束",
        },
        {
            "role": "challenger",
            "claim": "没有线下交付与纠纷处理，平台无法验证交易闭环。",
            "reason": "订单只留痕不能证明商品真的完成交易。",
            "evidence": "反对意见：缺少状态迁移证据",
            "assumptions": ["本期不接支付"],
            "impact": "高风险异议，必须给出验证条件",
        },
    ]


def _demo_cluster_theme(role: str) -> str:
    return {
        "product": "范围与主路径",
        "user": "安全与举报",
        "architect": "技术选型与可回放",
        "challenger": "反例与交易闭环",
    }[role]


def _demo_critique_round_one() -> list[dict]:
    return [
        {
            "role": "product",
            "reason": "用范围说明回应线下交付质疑。",
            "objections": [{
                "target_id": "C004",
                "category": "tradeoff",
                "content": "线下交付不在本期范围，但需要登记为试做验证项。",
                "severity": "medium",
                "evidence": "范围草案第 2 条",
                "open": True,
            }],
            "stance": {"stance": "Conditional", "reason": "范围可交付，线下流程待验证"},
        },
        {
            "role": "user",
            "reason": "技术选型需要补并发证据。",
            "objections": [{
                "target_id": "C003",
                "category": "fact",
                "content": "SQLite 并发写入需要一条可重复的验证。",
                "severity": "low",
                "evidence": "本地演示可能同时有两个标签页",
                "open": True,
            }],
            "stance": {"stance": "Conditional", "reason": "举报处置补齐后可同意"},
        },
        {
            "role": "architect",
            "reason": "信用体系缺少数据来源。",
            "objections": [{
                "target_id": "C002",
                "category": "tradeoff",
                "content": "信用分需要历史交易样本，本期先不承诺。",
                "severity": "medium",
                "evidence": "数据模型没有评分表",
                "open": True,
            }],
            "stance": {"stance": "Conditional", "reason": "技术方案自洽"},
        },
        {
            "role": "challenger",
            "reason": "订单只留痕不足以验证交易闭环。",
            "objections": [{
                "target_id": "C001",
                "category": "value",
                "content": "下单必须记录状态迁移与事件证据，否则只是信息墙。",
                "severity": "high",
                "evidence": "缺少订单状态与回放记录",
                "open": True,
            }],
            "stance": {"stance": "Disagree", "reason": "交易闭环尚未可验证"},
        },
    ]


def _demo_critique_round_two() -> list[dict]:
    return [
        {
            "role": "product",
            "reason": "同意把线下交付延期到试做验证。",
            "objections": [],
            "resolved_ids": ["O001"],
            "resolution_reasons": {"O001": "线下交付保留为试做验证条件，不影响本期主路径。"},
            "stance": {"stance": "Conditional", "reason": "范围与验证条件已对齐"},
        },
        {
            "role": "user",
            "reason": "并发验证条件已补充。",
            "objections": [],
            "resolved_ids": ["O002"],
            "resolution_reasons": {"O002": "增加 SQLite 并发写入单元测试，失败即阻断。"},
            "stance": {"stance": "Conditional", "reason": "举报与并发均已有验证"},
        },
        {
            "role": "architect",
            "reason": "信用体系明确延期。",
            "objections": [],
            "resolved_ids": ["O003"],
            "resolution_reasons": {"O003": "信用评分列入后续样本积累，不在本期实现。"},
            "stance": {"stance": "Conditional", "reason": "技术边界清晰"},
        },
        {
            "role": "challenger",
            "reason": "订单状态与举报处置已补验收，但举报后的处置仍需跟踪。",
            "objections": [{
                "target_id": "C001",
                "category": "value",
                "content": "举报后进入 REVIEW 的处置时限需要记录。",
                "severity": "low",
                "evidence": "新增 REQ-04 验收条件",
                "open": True,
            }],
            "resolved_ids": ["O004"],
            "resolution_reasons": {"O004": "订单状态 CREATED→RESERVED 写入事件，并绑定验收测试。"},
            "stance": {"stance": "Conditional", "reason": "核心闭环可验证，剩余项带入验证计划"},
        },
    ]


def _demo_check(objection_id: str) -> str:
    return {
        "O001": "试做阶段验证线下交付",
        "O002": "TEST-UNIT-003 SQLite 并发写",
        "O003": "观察真实交易样本后再评估信用分",
        "O004": "TEST-REQ-003 订单状态迁移",
        "O005": "TEST-REQ-004 举报后 REVIEW 与下架",
    }.get(objection_id, "随 R1 进入后续验证计划")


def _demo_proposal_reason(role: str) -> str:
    return {
        "product": "范围、排期与验证条件一致。",
        "user": "举报处置和并发风险均有验证步骤。",
        "architect": "接口、错误码和响应体可以落地。",
        "challenger": "剩余项已保留编号，不会被静默丢弃。",
    }[role]


def _demo_signoffs() -> list[dict]:
    return [
        {"role": "product", "stance": "Conditional",
         "reason": "主路径完整，线下交付延期已登记。"},
        {"role": "user", "stance": "Conditional",
         "reason": "举报与并发验证已写入验收条件。"},
        {"role": "architect", "stance": "Conditional",
         "reason": "六块设计契约完整，错误码可追溯。"},
        {"role": "challenger", "stance": "Conditional",
         "reason": "订单与举报均有证据绑定，剩余项带入验证计划。"},
    ]


def _demo_semantic_reason(role: str) -> str:
    return {
        "product": "需求覆盖完整，未发现范围缺口。",
        "user": "举报与下架路径有可验证的验收条件。",
        "architect": "操作、错误码、字段边界与响应体一致。",
        "challenger": "非功能约束与延期项都保留在设计记录中。",
    }[role]


def run_discussion_demo(idea: str = "为校园二手交易做一个可追溯的小程序闭环。") -> dict:
    controller = DiscussionController(idea)
    state = controller.run_demo()
    return {
        **state,
        "stage_order": list(DISCUSSION_STAGES),
        "role_labels": ROLE_LABELS,
    }
