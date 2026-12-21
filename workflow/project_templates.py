"""Product planning hints and deterministic limits of the shipping executors."""
import re


# A selectable profile, an accessory and a roadmap entry confer different rights.
# The model may suggest a profile but cannot promote an unavailable one.
CATALOG = {
    "T01": ("展示网站", "web", "页面入口、导航与布局"),
    "T02": ("交互工具", "web", "有效输入、非法输入与恢复"),
    "T03": ("前端 SPA", "planned", "框架构建、路由与状态"),
    "T04": ("后台管理", "registry", "单表增改删、版本冲突、角色权限与审计"),
    "T05": ("全栈 Web 应用", "split", "页面、服务与数据库联合验收"),
    "T06": ("REST API 服务", "rest", "独立请求、数据库对账与重启"),
    "T07": ("桌面应用", "planned", "目标应用打包、启动与离线运行"),
    "T08": ("命令行工具", "legacy", "仅旧版需求看板样例"),
    "T09": ("数据分析项目", "planned", "输入数据、计算准确性与结果复现"),
    "T10": ("数据可视化", "component", "分类或金额统计与明细逐项对账"),
    "T11": ("AI 应用", "planned", "模型回答、引用与异常恢复"),
    "T12": ("已有项目维护", "component", "仅合流内版本，核对改动范围并重新验收"),
}


def options(previous):
    """Give the product agent deliverable choices, never a menu the user must select."""
    return [dict(id=key, name=name, scope=scope, acceptance=checks)
            for key, (name,scope,checks) in CATALOG.items()
            if scope not in ("planned","legacy") and (key != "T12" or previous)]


_TRADE = re.compile(r"(?:二手|闲置)(?:物品|商品)?交易(?:平台|系统|网站|应用)")
_ONLY = r"(?<!不)(?<!别)(?<!不要)(?:只|仅)(?!读|是)(?:想|需要|需|要)?(?:做|看|交付|提供|开发|实现|制作|生成)?(?:一个)?"
_API = r"(?:后端接口|(?:rest(?:ful)?)?api|接口|纯后端)"
_PAGE = r"(?:静态(?:页面?|网页|网站|原型|展示)|独立网页|纯前端|(?:交互|网页|页面|界面)?原型|效果图)"
_OMIT = r"(?:不需要|不要|不做|无需|不用|不含|不想要)(?:任何)?"
_LOCAL_ACTION = re.compile(r"交互原型|交互工具|计算|筛选|提交|编辑|换算|表单|计时|录入|保存|搜索|检索|拖拽")


def _scope(message, memo, previous):
    """The submitted request controls the deliverable. A model may suggest, never waive, a constraint."""
    text = re.sub(r"[ \t]+", "", message).casefold()
    kind, gaps = memo["kind"], memo["unmet"]
    parts = re.split(r"[，,。；;！!？?\n]|但(?:是)?", text)
    omit_backend = re.search(_OMIT + r"(?:后端|服务端)", text)
    omit_frontend = re.search(_OMIT + r"(?:前端|页面|界面)", text)
    page_only = bool(omit_backend or any(
        re.search(_ONLY + r"(?:静态|前端|界面|页面|" + _PAGE + ")", part)
        or re.search(_ONLY + r".{1,32}?(?:" + _PAGE + r"|的前端)$", part)
        or re.search(r"^(?:纯前端|静态原型|仅展示$|只展示$)", part)
        for part in parts))
    api_only = bool(omit_frontend or any(
        re.search(_ONLY + r"(?:.{0,32}?" + _API + r"|后端(?!管理)|.{1,32}的后端$)", part)
        or re.search(r"(?<!不)纯后端|(?:平台|系统|应用)的?" + _API + "$", part)
        for part in parts))
    stated = re.sub(_OMIT + r"(?:原型|全栈|前后端分离|静态页面?|静态网页)", "", text)
    needs_ui = re.search(r"前后端分离|全栈(?!工程师|开发者)|还要前端|包含前端|带操作页面|前端和后端|前端与后端", stated)
    prototype = bool(page_only or re.search(r"原型|静态展示|静态页|静态网页|单机离线", stated))
    if page_only and kind != "static_web":
        gaps.append("要求仅交付页面，当前方案附带后端，请先核对交付范围。")
    if api_only and kind != "rest_api":
        gaps.append("仅接口需求不能交付前端。")
    if needs_ui and kind != "split_web":
        gaps.append("当前方案没有同时交付前端、后端与数据库。")
    if not previous and _TRADE.search(text) and not prototype and not re.search(r"预订|预定|预约|不做交易", text):
        if memo["domain"] != "exchange" or kind == "static_web":
            gaps.append("二手平台需覆盖发布、独占下单、交付与收货，请确认完整交易方案。")
        elif kind == "rest_api" and not api_only:
            gaps.append("完整交易平台需要可操作的页面。如已有客户端，请明确只交付交易接口。")
    if previous and re.search(r"(?:只|仅)(?:需要|需|要)?(?:修改|调整|优化|更换|改|换)(?:一下)?"
                              r"(?:主题|配色|样式|颜色|简称|品牌|清单)", text):
        old = previous.get("architecture") or {}
        if old.get("kind") and (old["kind"], old.get("domain")) != (kind, memo["domain"]):
            gaps.append("本轮限定为局部修改，不能同时变更交付形态或业务范围。")
    return prototype


def _selection(key, domain):
    """Compare only delivery paths in the catalog, never roadmap or add-on entries."""
    if key in ("T01", "T02"):
        reason = ("交付入口是独立网页，重点检查内容、导航和布局。" if key == "T01" else
                  "在浏览器内完成交互，重点检查输入、操作结果和异常恢复。")
        alternatives = [("T05", "会增加服务端和数据库的部署工作。"),
                        ("T06", "仅提供接口，缺少可操作的网页。")]
    elif key == "T06":
        reason = "交付独立服务供客户端调用，需核对接口响应、数据库写入和重启后的结果。"
        alternatives = [("T02", "网页内的本地操作无法供其他客户端调用。"),
                        ("T05", "会额外交付页面和浏览器验收流程。")]
    else:
        reason = {
            "registry": "在管理页面维护共享台账，服务端负责角色权限、并发版本和操作审计。",
            "reservation": "用户在页面选择资源和时段，服务端统一防止预约冲突并保存取消结果。",
            "marketplace": "页面展示物品可用状态，服务端处理单件独占和取消后的恢复。",
            "exchange": "买家和卖家在页面操作，服务端统一校验订单归属、商品锁定和交接状态。",
            "campus_expense": "报销与审批需要分角色操作，服务端保存记录并核对预算。",
        }.get(domain, "页面与服务共享业务数据，需联合验证操作结果、角色权限和持久化。")
        alternatives = [("T02", "独立网页无法在服务端校验共享数据。"),
                        ("T06", "只有接口，缺少用户直接操作的页面。")]
    return dict(selected=key, reason=reason, alternatives=[
        dict(id=code, name=CATALOG[code][0], reason=why) for code, why in alternatives
    ])


def assess(memo, message, previous):
    kind, domain = memo["kind"], memo["domain"]
    gaps = memo["unmet"]
    if kind == "other":
        return
    # Honor explicit delivery constraints even when the proposed brief omitted them.
    prototype = _scope(message, memo, previous)
    if kind == "static_web" and not prototype:
        if re.search(r"多人共享|多用户|只读角色|管理员和|并发写入|事务回滚|操作审计|审计日志|后端服务|增删改查.{0,8}权限|台[账帐]管理系统", message):
            gaps.append("用户需要服务端共享或权限校验，不能以独立网页替代。")
        if re.search(r"教务管理系统|教务系统|(?:学校|校园)财务系统", message):
            gaps.append("完整业务系统需要独立后端和可核实的业务规则。若只需演示界面，请注明原型。")
    if not prototype:
        for part in re.split(r"[，,。；;\n]", message):
            if re.search(r"不要|不用|不需要|无需|参考|类似|好像|不做|不要求", part):
                continue
            for key, pattern in (
                ("T03", r"(?:使用|必须用|采用|用|基于)\s*(?:React|Vue|Angular)\b|(?:React|Vue)\s*(?:项目|单页应用)"),
                ("T07", r"打包成\s*(?:exe|安装包)|(?:做|开发|生成|交付)(?:一款|一个)?(?:Windows\s*)?桌面(?:应用|程序|软件)"),
                ("T08", r"(?:生成|做|开发|交付)(?:一个)?(?:Python\s*)?(?:命令行工具|CLI\b)"),
                ("T09", r"(?:使用|用|基于)\s*Pandas\b|(?:交付|生成)\s*(?:Jupyter|ipynb)"),
                ("T11", r"接入.{0,8}(?:大模型|LLM|模型 API)|RAG\s*(?:知识库|问答)|向量检索")):
                if re.search(pattern, part, re.I):
                    name, _, condition = CATALOG[key]
                    gaps.append(f"当前尚不能按指定方式交付{name}，仍需支持{condition}。")
    if kind == "rest_api":
        key = "T06"
    elif kind == "split_web":
        key = "T04" if domain == "registry" else "T05"
    else:
        text = " ".join([message, *memo["operations"]])
        key = "T02" if _LOCAL_ACTION.search(text) else "T01"
    labels = [key]
    if kind == "split_web" and (domain in ("registry","campus_expense") or memo.get("analytics")):
        labels.append("T10")
    if previous:
        labels.append("T12")
    memo["templates"] = [dict(id=k, name=CATALOG[k][0], criteria=CATALOG[k][2]) for k in labels]
    memo["unmet"] = list(dict.fromkeys(gaps))
    if not memo["unmet"]:
        memo["selection"] = _selection(key, domain)
