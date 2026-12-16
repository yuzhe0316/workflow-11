"""图二的 10 节点白盒研发流水线定义。

节点顺序、依赖与中文标题和主界面工作流保持一致：
需求录入 → 多角色需求会议 → 设计规格 → 任务编排 → 前置设计评审
→ 编码与单元自测 → 自动化接口测试 → 端到端集成验收 → 质量审查与返修
→ ZIP 封存复验。

本模块只放纯数据，不依赖引擎或数据库。
"""

from __future__ import annotations

WORKFLOW_ID = "whitebox"
WORKFLOW_LABEL = "白盒研发流水线"
WORKFLOW_SUMMARY = "10 节点、四层区块；缺陷逐条核销，产物与测试真实落盘。"

NODES = (
    {
        "id": "intake", "code": "WB01", "title": "需求录入",
        "role": "product", "role_label": "产品分析", "block": "requirement",
        "depends_on": (),
        "description": "澄清目标、约束与假设，冻结需求基线。",
    },
    {
        "id": "meeting", "code": "WB02", "title": "多角色需求会议",
        "role": "meeting", "role_label": "三席会议", "block": "requirement",
        "depends_on": ("intake",),
        "description": "产品、架构、质疑三席并发提案，再交叉质疑并收敛。",
    },
    {
        "id": "spec", "code": "WB03", "title": "设计规格",
        "role": "architect", "role_label": "架构设计", "block": "requirement",
        "depends_on": ("meeting",),
        "description": "形成需求规格、架构、数据模型、接口契约与验收条件。",
    },
    {
        "id": "planning", "code": "WB04", "title": "任务编排",
        "role": "team", "role_label": "任务、排期与估算组", "block": "planning",
        "depends_on": ("spec",),
        "description": "WBS 拆解、依赖 DAG、关键路径与工作量估算。",
    },
    {
        "id": "design_review", "code": "WB05", "title": "前置设计评审",
        "role": "review", "role_label": "三席设计评审", "block": "planning",
        "depends_on": ("planning",),
        "description": "测试计划、RMMM 风险矩阵与设计检查清单前置评审。",
    },
    {
        "id": "coding", "code": "WB06", "title": "编码与单元自测",
        "role": "team", "role_label": "核心、入口与测试组", "block": "delivery",
        "depends_on": ("design_review",),
        "description": "分工实现后端、CLI 和测试并真实运行单元测试。",
    },
    {
        "id": "api_test", "code": "WB07", "title": "自动化接口测试",
        "role": "team", "role_label": "契约与边界测试组", "block": "delivery",
        "depends_on": ("coding",),
        "description": "按契约生成用例并运行接口测试，记录覆盖率与失败项。",
    },
    {
        "id": "e2e_test", "code": "WB08", "title": "端到端集成验收",
        "role": "team", "role_label": "流程与验收测试组", "block": "delivery",
        "depends_on": ("api_test",),
        "description": "从用户入口跑通完整生命周期，核对每条验收条件。",
    },
    {
        "id": "review", "code": "WB09", "title": "质量审查与返修",
        "role": "review", "role_label": "三席项目审查", "block": "assurance",
        "depends_on": ("e2e_test",),
        "description": "三席并发审查并登记混合缺陷，逐条返修、独立核销后再放行。",
    },
    {
        "id": "release", "code": "WB10", "title": "ZIP 封存复验",
        "role": "builder", "role_label": "项目执行 Agent", "block": "assurance",
        "depends_on": ("review",),
        "description": "生成源码 ZIP、校验和清单，并在冷启动目录重跑测试。",
    },
)

# 区块用于展示交接，各区块内部按任务派发协作角色。
BLOCKS = (
    {
        "id": "requirement", "label": "需求发现区块", "lead": "需求发现主控 Agent",
        "mission": "把原始需求变成可验收的冻结规格。",
        "handoff": "向计划区块交付需求基线、三席决议、设计规格与接口契约。",
        "nodes": ("intake", "meeting", "spec"),
    },
    {
        "id": "planning", "label": "计划治理区块", "lead": "项目执行 Agent",
        "mission": "把规格变成可执行计划，并前置质量门。",
        "handoff": "向实现区块交付任务 DAG、测试计划、RMMM 与准入条件。",
        "nodes": ("planning", "design_review"),
    },
    {
        "id": "delivery", "label": "实现验证区块", "lead": "项目执行 Agent",
        "mission": "分工编码并完成单元、接口、端到端三层验证。",
        "handoff": "向审查区块交付可运行源码与三层测试证据。",
        "nodes": ("coding", "api_test", "e2e_test"),
    },
    {
        "id": "assurance", "label": "审查发布区块", "lead": "项目执行 Agent",
        "mission": "登记混合缺陷、逐条核销，封存并冷启动复验。",
        "handoff": "向交付方交付缺陷核销台账、ZIP、校验和与冷启动结果。",
        "nodes": ("review", "release"),
    },
)

NODE_BY_ID = {node["id"]: node for node in NODES}
NODE_BY_CODE = {node["code"]: node for node in NODES}
NODE_INDEX = {node["id"]: index for index, node in enumerate(NODES)}
NODE_IDS = tuple(node["id"] for node in NODES)
BLOCK_BY_ID = {block["id"]: block for block in BLOCKS}
BLOCK_BY_NODE = {
    node_id: block["id"]
    for block in BLOCKS
    for node_id in block["nodes"]
}


def public_nodes():
    """给前端/API 的节点元数据（tuple 转 list，保证 JSON 可序列化）。"""
    return [
        {**node, "depends_on": list(node["depends_on"])}
        for node in NODES
    ]


def public_blocks():
    """区块元数据：Router 之下的四个主控区块。"""
    return [
        {**block, "nodes": list(block["nodes"])}
        for block in BLOCKS
    ]


def block_of(node_id):
    block_id = BLOCK_BY_NODE.get(node_id)
    return BLOCK_BY_ID.get(block_id)


def block_id_of(node_id):
    return BLOCK_BY_NODE.get(node_id)


def next_node(node_id):
    index = NODE_INDEX.get(node_id)
    if index is None or index + 1 >= len(NODES):
        return None
    return NODES[index + 1]


def node_label(node_id):
    return NODE_BY_ID.get(node_id, {}).get("title", node_id)
