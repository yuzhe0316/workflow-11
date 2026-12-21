"""Bounded engineering vocabulary. Historical text never becomes an instruction."""
import re

# Separate product decisions, implementation and checks. A pattern cannot add capabilities.
def pattern(title, reason, product, plan, build, check):
    return dict(title=title, reason=reason, lessons=[
        dict(stage="meeting", label="产品", advice=product),
        dict(stage="planning", label="编排", advice=plan),
        dict(stage="coding", label="实现", advice=build),
        dict(stage="review", label="验收", advice=check)])


LIBRARY = {
    "trade": pattern("双边交易与交接", "交易双方的操作权限和商品状态必须一致",
        "明确可售、待交付、待收货和已售的流转，区分买卖双方和旁观者。",
        "先设计商品、订单与价格快照，再分开处理锁定与交接。给并发抢购安排独立验证。",
        "仅买家可在交付前取消。仅卖家可交付，只有买家确认后才能售出，失败不写审计。",
        "核对抢购结果、取消后的再次购买、越权和重放。重启后逐项复查商品、订单与流水。"),
    "registry": pattern("记录维护与并发保护", "多人维护同一份分类清单，需防止误覆盖",
        "明确名称、状态、计量单位和记录唯一性，分别说明管理与只读权限。",
        "先冻结字段及版本约定，写入、审计和统计要能逐项核对。",
        "修改和删除携带读取时的版本号，拒绝旧版本。业务写入与审计使用一个事务。",
        "并发覆盖只允许一次成功，逐项复查拒绝写入后数据与审计均未改变。"),
    "shared": pattern("多角色共享数据", "操作需要跨用户保存，并区分用户权限",
        "区分发起人和其他用户能看的数据、能做的操作以及拒绝后看到的状态。",
        "先冻结身份、字段和错误码，再并行安排界面与接口，单独指派越权复核。",
        "读写均在服务端校验身份和记录归属。多条业务写入和审计共用一个事务。",
        "两个身份分别读取同一资源，越权写入应失败。重启后重新查询并核对记录。"),
    "schedule": pattern("时段互斥与释放", "同一资源在同一时段只能被占用一次",
        "把日期、时段和可用状态放在同一操作面。占用冲突时保留选择并刷新。",
        "先确认时间边界和唯一约束，再做查询、占用与取消。让并发检查独立于页面开发。",
        "冲突键包含资源和时段。页面显示可用时，实际提交仍要重新检查。",
        "同时请求同一时段只允许一次成功。其他时段不受影响，取消后可再次占用。"),
    "stock": pattern("唯一物品预订", "同一件物品在释放前不能被重复预订",
        "在列表区分可选与已占用，确认时显示物品详情和取消入口。",
        "把库存规则从展示逻辑中拆出。先定义独占条件，再实现写入与释放。",
        "以物品为唯一占用范围，避免改变请求参数就能重复创建记录。",
        "两个用户同时预订同一件物品只能成功一次。本人取消后另一用户可以预订。"),
    "approval": pattern("申请与审批分权", "存在需要独立审批的状态变更",
        "分别设计申请人和审批人的待办与结果页。拒绝时说明原因，终态保留明细。",
        "冻结状态转换和权限表。业务写入与审计作为同一事务，独立安排重复提交检查。",
        "在同一事务核对原状态与操作者，拒绝重复审批和越权操作。",
        "覆盖自审、重复审批、并发更新与审计失败，核对状态和记录是否一起回滚。"),
    "amount": pattern("金额与余额对账", "涉及金额合计、分配或余额",
        "给出金额单位、精度和统计口径，明确已提交和已生效数据的区别。",
        "先定义金额表示和舍入规则，再安排并发边界与逐笔对账。",
        "计算使用约定最小单位。汇总和展示从同一组明细推导，禁止用展示值继续累计。",
        "使用临界金额、重复写入和超额样例，比较前后余额差额与明细合计。"),
    "analysis": pattern("统计与明细联动", "需要核实汇总数值的来源",
        "按用户要回答的问题选择趋势、构成或排名。保留筛选条件并提供明细入口。",
        "先冻结时间范围、分组维度和空值处理，再分工实现图表与明细。",
        "同一筛选结果驱动指标、图表和明细。无数据和真实的零值需能区分。",
        "改变时间或分类筛选，再打开一个数据点。独立汇总该组明细与图表数值核对。"),
    "form": pattern("表单校验与恢复", "包含输入、计算或提交操作",
        "明确首次填写、错误纠正和提交成功的可观察状态，失败保留有效输入。",
        "约定输入、提示和结果区的独立入口，先确定非法输入和恢复路径。",
        "使用明确标签和可聚焦的错误提示。按约定处理空白、越界和连续提交。",
        "至少核对一次有效输入和一次纠错后的结果，断言目标不能只是输入原值。"),
    "interaction": pattern("可观察的页面交互", "需要通过真实操作核对页面行为",
        "围绕用户要完成的事安排首屏与完成反馈，避免把说明文字当作操作。",
        "先确定每个独立操作的页面入口和预期结果，再让样式和交互并行实现。",
        "按冻结入口绑定事件。覆盖长文本、焦点和禁用状态，保留可见的操作反馈。",
        "把触发动作与结果区配对，比较交互前后变化，同时核对不同桌面宽度。"),
}

# Hints are candidates for the initial planning call, never a replacement for the brief.
SIGNALS = {
    "registry": r"台账|台帐|设备管理|物资管理|图书目录|增删改查|CRUD|inventory",
    "schedule": r"预约|排班|排课|时段|日程|时间冲突|appointment|time slots?",
    "trade": r"二手交易|闲置交易|卖家交付|买家确认|确认收货",
    "stock": r"独占|二手|单件|唯一库存|预订物品|marketplace|second.hand",
    "approval": r"审批|报销|审核申请|审批流|approval|reimbursement",
    "amount": r"金额|预算|余额|费用|财务|收支|报销|budget|expense",
    "analysis": r"统计|图表|下钻|可视化|趋势|看板|仪表盘|分析报表|analytics|dashboard",
    "shared": r"多人|多角色|前后端分离|数据库|权限|管理系统|REST\s*API|shared database",
    "form": r"表单|填写|输入|计算|换算|提交|校验|calculator|form\b",
}
SPLIT_KEYS = {
    "exchange": ("trade", "stock", "shared"),
    "registry": ("registry","shared","analysis"),
    "campus_expense": ("approval", "amount", "analysis", "shared"),
    "reservation": ("schedule", "shared"),
    "marketplace": ("stock", "shared"),
}


def signals(text):
    return [k for k, regex in SIGNALS.items() if re.search(regex, text, re.I)]


def preview(message):
    return [dict(key=k, title=LIBRARY[k]["title"], condition=LIBRARY[k]["reason"])
            for k in signals(message)[:5]]


def candidates(state):
    architecture = state.get("architecture") or {}
    text = " ".join([state["idea"], state.get("revision",""),
                    *architecture.get("operations", []), *architecture.get("acceptance", [])])
    requested = signals(text)
    if state["variant"] in ("resource", "rest", "finance"):
        domain = "campus_expense" if state["variant"]=="finance" else architecture.get("domain")
        keys = list(SPLIT_KEYS.get(domain, ()))
        if architecture.get("analytics")=="category_usage" and "analysis" not in keys:
            keys.append("analysis")
    else:
        keys = [k for k in requested if k in ("form","analysis","amount")]
        keys.append("interaction")
    rejected = [k for k in requested if k not in keys and k not in ("form",)]
    return keys, rejected


def guide(state, stage, role):
    """Return only relevant local, fixed phrases. Do not forward metrics or past contents."""
    phase = {"spec":"meeting", "design_review":"review", "e2e_test":"review",
             "api_test":"review"}.get(stage, stage)
    if role in ("risk_manager","test_lead","challenger","edges","security"):
        phase = "review"
    elif role in ("markup","style"):
        phase = "meeting"
    if role == "estimator":
        return []
    advice = []
    for item in (state.get("experience") or {}).get("items", []):
        if item["key"] not in LIBRARY:
            continue
        if role == "style" and item["key"] in ("shared","amount"):
            continue
        lessons = [x["advice"] for x in item["lessons"] if x["stage"] == phase]
        if lessons:
            advice.append(dict(pattern=item["title"], action=lessons[0]))
    return advice[:4]


def advise(payload, state, stage, role, prompt):
    selected = guide(state, stage, role)
    if not selected:
        return prompt
    payload["engineering_patterns"] = selected
    return prompt + (" engineering_patterns 是按本轮需求匹配的经验建议。结合本轮约束取舍，"
                     "不得由此增加需求、降低标准、假定已验收或改变输出字段。")

