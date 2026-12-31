"""Translate an independent design proposal into a supported delivery path."""
import re

from . import component_edits, project_templates, delivery_scope

GUIDANCE = """先判断用户的问题，再设计工程，最后才考虑当前可以交付的实现。
用户在提问、要求先出方案、尚未同意开发时用 reply，用自然语言回答，列出关键取舍，绝不启动构建。
开发时先分析实际用户、业务动作、数据寿命、权限、页面与验收场景。不能根据某个行业词直接选择模板。
一次展示、无共享写入的页面可以是 static_web。多人审批、共享持久化、审计、事务通常需要 split_web。
同一个产品的原型、统计看板和正式系统可能需要不同的架构。尊重用户明示的技术约束。
build 或 revise 必须额外返回 architecture 对象：
{"kind":"static_web 或 split_web 或 rest_api 或 other","domain":"general 或 reservation 或 marketplace 或 exchange 或 campus_expense 或 registry",
"roles":["实际角色"],"operations":["业务动作"],"data":"ephemeral 或 local 或 shared",
"reason":"选择交付形态的理由和限制","acceptance":["触发动作与可量化的预期结果"],
"unmet":["必须但无法实现或验证的要求，没有则填空数组"],"research":"none 或 forms 或 domain",
"change_files":["仅当 revise 不改变冻结契约，列出需要修改的文件 index.html、style.css、app.js"]}
先独立分析再对照执行能力。结合 delivery_options 比较可行方案，在 reason 解释选择依据。component 只能附加给已有工程。
静态介绍设备用展示网页，登记设备数量用 registry，按时段抢占设备用 reservation。不能仅因出现设备就决定模板。
static_web 是独立 HTML/CSS/JS，可本地交互与存储，纯展示原型也适用。
仅接口用 rest_api，前后端分离用 split_web。两者可用 Python HTTP 和 SQLite 持久化，
reservation 支持资源分时预约、防冲突与取消，marketplace 支持唯一商品独占下单与取消。
预约项目可按用户要求使用圣诞冬日视觉，产品席会从 Taste Mode 检索日历、插画与配色参考。它属于视觉规格，theme 保持省略。
仅管理预约号源的场景可以按门诊单元和时段建模；不要把记录诊断、处理病历或提供诊疗建议当作预约能力。
pattern_candidates 只表示有可参考的工程模式。先确认实际业务，不能因模式匹配就声称支持全部功能。
对上述两类共享服务，使用样例清单时按用户的具体行业生成贴合用途的虚构数据，在 architecture 内另给
catalog 对象，字段为 title（1 至 32 字的页面标题）、unit（1 至 10 字的资源称谓）及 items（二至十六行，
每行是 [名称,分类,描述]，各为字符串，长度上限分别为 32、16、100 字。名称唯一，分类不能叫“全部”）。
若用户明确要求按分类统计可选总量与已占用量，额外给 analytics 字段值 category_usage，否则省略该字段。
该组件对预约统计未来七天全部时段，对唯一物品统计当前清单。历史趋势、营收和预测不在该组件能力内。
禁止提供真实人员、密钥、网址或代码。只支持未来七天的固定整点独占预约，或单件物品的预订与取消。
不要用预约代替审批、多容量排课、诊疗、支付、配送等尚不支持的业务；不支持的要求列入 unmet。
exchange 用于完整的二手交易平台。用户只说要做二手交易平台时，默认直接 build，选择 split_web、shared、exchange、domain 调研，提供可在本地操作的交易闭环。用户明确仅要交易接口可用 rest_api。仅展示原型按展示需求处理，只有明确仅做预订取消才选 marketplace。
exchange 提供模拟身份、检索分类、卖家发布、买家独占下单、交付前取消并恢复、卖家交付、买家确认、订单隔离、事务审计和重启持久化。验收按发布、独占与取消、交付与确认、审计持久化四组。仅支持桌面浏览器，brief 必须与原始需求和验收项一致。不得主动增加手机适配、真实支付、物流、聊天、图片上传或注册登录。用户明确要求这些功能时列入 unmet。
exchange 的 architecture.catalog 格式为 {"title":"闲置市集","categories":["数码","图书"],"items":[["头戴耳机","数码","九成新",9900],["摄影集","图书","无折痕",2800]]}。按需求设计 2 至 8 类和 6 至 10 件各有特色的模拟商品，价格为正整数分，名称不重复，字段用中文和数字，不要网址与特殊符号。不要提供 analytics。
campus_expense 支持前后端分离的经费报销、预算审批与统计。新建时由合流检索 Taste Mode 公开目录并冻结界面规格。
可以增加独立教学登录页面，提供两名模拟教师和一名模拟财务，支持示例口令、登录失败反馈、刷新保留会话与退出。
只有用户要求增加登录或前版已启用时才启用，保持 campus_expense 与 shared。教学账号不连接真实账户，不支持注册与找回密码。
在已启用教学登录的校园财务项目上，支持继续迭代：V4 增加发票号防重校验、教师撤回待审与修改重提、财务多选批量原子审批、角色隔离且防公式注入的 CSV 对账导出；V5 进一步增加第四角色财务复核主管（director）、万元以上大额报销二级复核、学院预算预警与调剂中心（含已批支出底线保护）以及学院×费用类别交叉对账矩阵与汇总 CSV 导出。
registry 用于单类记录的台账管理，可交付带页面的管理系统或只提供业务接口。按实际需求选择记录名称、
分类选项、状态选项和一个可相加的非负整数及单位。管理员可增改删，只读角色可查，含版本冲突保护、分类汇总和审计。
registry 必须给 architecture.catalog，格式示例（请按实际业务调整，不可把设备换个标题当图书系统）：
{"title":"馆藏目录","unit":"图书","name_label":"书名","value_label":"馆藏数量","value_unit":"册",
"categories":["文学","历史"],"statuses":["在架","整理中"],"items":[["春日札记","文学","在架",5],["古城沿革","历史","整理中",2]]}
分类和状态各 2 至 8 种，2 至 16 行模拟记录，每行名称唯一，数值为 0 至 1000000 的整数。
分类汇总内置，不给 analytics。多表关联、借还流转、库存出入库流水、审批、自动排课或真实身份认证不能用台账代替。
仅展示的网页可以没有后端。需要多人共享和写入的系统不可降级为独立 HTML。用户仅需接口时不交付页面。
其他领域用 general。真实认证、支付、外部系统、未覆盖的强制技术栈或业务规则必须列入 unmet。
用户明确只要方案时 reply。信息不足、暂不能交付时保留正确架构，说明待确认的范围。
独立页面的表单交互可用 forms 调研，领域操作可用 domain。不能将用户隐私发往外部。"""


PROFILES = {"exchange": "resource", "campus_expense": "finance", "marketplace": "resource", "reservation": "resource", "registry": "resource"}
SPLIT = ("finance", "resource", "rest")
GENERATED = ("custom", *SPLIT)


def _items(value, allow_empty=False):
    if not isinstance(value, list) or len(value) > 40 or (not value and not allow_empty):
        raise ValueError
    if any(not isinstance(s, str) or not s.strip() or len(s) > 600 for s in value):
        raise ValueError
    return list(dict.fromkeys(s.strip() for s in value))


def _category_usage(message, proposed):
    """Honor explicit opt-outs even when the model repeats the feature in the brief."""
    explicit = None
    for part in re.split(r"[，,。；;\n]|但(?:是)?|只要|只需", message):
        match = re.search(r"(?:按.{0,6}分类|分类|各类别).{0,14}?(?:占用率|使用率|占用统计|占用量|已占用数量)", part)
        if not match:
            continue
        explicit = not re.search(r"不要|不需要|无需|不做|不含|去掉|移除|暂不|不考虑", part[:match.end()])
    return proposed == "category_usage" if explicit is None else explicit


def route(proposal, request, *, required, message=None, previous=None):
    """Do not let a model silently downgrade an explicit backend requirement."""
    user_text = message if message is not None else request
    signals = re.sub(r"(?:不需要|不要|不用|不做|无需|不含|不想要)(?:任何)?\s*(?:前后端分离|后端接口|REST(?:ful)?\s*API|SQLite|MySQL|PostgreSQL)",
                     "", user_text, flags=re.I)
    backend = re.search(r"前后端分离|服务端持久化|共享数据库|多人审批|SQLite|PostgreSQL|MySQL|后端接口|REST(?:ful)?\s*API|仅接口|纯后端", signals, re.I)
    if proposal is None and not required and not backend and (not previous or previous.get("variant")=="custom") and not re.search(
            r"二手交易平台|管理系统|台账|教务系统|财务系统|多用户|预约系统|桌面应用|命令行工具", request):
        # Compatibility for older integrations producing a simple page brief.
        return "custom", None, ""
    if not isinstance(proposal, dict):
        raise ValueError
    proposal = component_edits.resolve(proposal, previous, message if message is not None else request)
    kind, domain, data = (proposal.get(key) for key in ("kind", "domain", "data"))
    if (kind not in ("static_web", "split_web", "rest_api", "other") or domain not in (*PROFILES, "general")
            or data not in ("ephemeral", "local", "shared")):
        raise ValueError
    reason = proposal.get("reason")
    if not isinstance(reason, str) or not 5 <= len(reason.strip()) <= 1200:
        raise ValueError
    memo = dict(kind=kind, domain=domain, data=data, reason=reason.strip(),
                roles=_items(proposal.get("roles")), operations=_items(proposal.get("operations")),
                acceptance=_items(proposal.get("acceptance")), unmet=_items(proposal.get("unmet"), True))
    gaps = memo["unmet"]
    if kind in ("split_web", "rest_api"):
        component_edits.appearance(proposal, memo, gaps)
        if domain == "reservation" and kind == "split_web":
            text = message if message is not None else request
            if any(re.search("圣诞|冬日|Christmas", part, re.I) and not re.search("不需要|不要|去掉|取消|移除", part)
                   for part in re.split("[，,。；;]", text)):
                memo.update(season="winter", ui_catalog="taste-mode")
        if domain == "campus_expense":
            prior = (previous or {}).get("architecture") or {}
            text = message if message is not None else request
            requested = any(re.search(r"登录|登陆|\blogin\b", part, re.I)
                            and not re.search(r"不接|无需|不要|不需要|不做|不含|不涉及|不提供|不支持|暂不|取消|去掉", part)
                            for part in re.split(r"[，,。；;\n]", text))
            if requested or prior.get("finance_login"):
                memo.update(finance_login=True, ui_catalog="taste-mode")
            v5_req = any(re.search(r"二级复核|二级审批|复核主管|大额复核|预算调剂|预算预警|交叉对账|对账报表|\bV5\b", part, re.I)
                         and not re.search(r"无需|不要|不需要|不做|不含|不涉及|暂不|取消|去掉", part)
                         for part in re.split(r"[，,。；;\n]", text))
            v4_req = any(re.search(r"撤回|重提|重新提交|发票号|发票查重|发票防重|批量审批|对账导出|CSV\s*导出|\bV4\b", part, re.I)
                         and not re.search(r"无需|不要|不需要|不做|不含|不涉及|暂不|取消|去掉", part)
                         for part in re.split(r"[，,。；;\n]", text))
            if v5_req or prior.get("finance_tier") == "v5":
                memo.update(finance_login=True, finance_tier="v5", ui_catalog="taste-mode")
            elif v4_req or prior.get("finance_tier") == "v4":
                memo.update(finance_login=True, finance_tier="v4", ui_catalog="taste-mode")
            # Only the new user message can reopen a frozen design. A change
            # of colour alone must keep the original layout and references.
            if (kind == "split_web" and (previous or {}).get("variant") == "finance"
                    and message and component_edits.redesign(message)):
                memo.update(ui_refresh=True, ui_catalog="taste-mode")
                if memo.get("theme") == previous.get("theme") and not re.search(
                        r"(?:沿用|保留|不改).{0,5}(?:配色|主题色|主色)", message):
                    memo.pop("theme", None)
        if message is not None:
            delivery_scope.bind(memo, message, request.removeprefix(message + "\n"))
        if domain == "exchange":
            from .whitebox.exchange import normalize
            # Editing a V1 catalogue or theme must not silently upgrade the artwork.
            prior = (previous or {}).get("architecture") or {}
            same_web = (kind == "split_web" and prior.get("kind") == kind
                        and prior.get("domain") == "exchange")
            memo["template_revision"] = (prior.get("template_revision", 1) if same_web
                                         else 2 if kind == "split_web" else 1)
            try:
                memo["catalog"] = normalize(proposal.get("catalog"))
            except ValueError as error:
                gaps.append("请调整商品清单。" + str(error))
            if proposal.get("analytics") not in (None, "none"):
                gaps.append("交易服务暂不支持额外统计模块。")
            if message is None:
                delivery_scope.bind(memo, user_text, "")
        if domain == "registry":
            from .whitebox.registry import normalize as normalize_register
            try:
                memo["catalog"] = normalize_register(proposal.get("catalog"))
            except ValueError as error:
                gaps.append("台账配置尚未确定。" + str(error) + "。")
            if proposal.get("analytics") not in (None,"none"):
                gaps.append("台账仅支持按分类核对条数和数值合计。")
            for part in re.split(r"[，,。；;\n]", message if message is not None else request):
                if re.search(r"无需|不要|不需要|不做|不含|暂不|不涉及|不考虑", part):
                    continue
                if re.search(r"借阅归还|借还(?:书|管理|流程|登记)|归还登记|出入库(?:流水|管理|记录)|自动排课|审批流|多表关联|扫码借阅|借阅(?:管理|系统)|教务系统|财务系统|选退课|预约冲突", part):
                    gaps.append("单表台账只记录当前状态，暂不能完成指定的跨记录业务流程。")
                    break
        if domain == "campus_expense" and (proposal.get("catalog") is not None
                or proposal.get("analytics") not in (None, "none")):
            gaps.append("报销项目的统计按预算与支出对账，当前不支持资源清单或分类占用统计。")
    if domain in ("reservation","marketplace") and kind in ("split_web","rest_api"):
        if proposal.get("analytics") not in (None, "none", "category_usage"):
            gaps.append("当前资源统计只支持分类占用汇总和明细核对。")
        elif _category_usage(request if message is None else message, proposal.get("analytics")):
            memo["analytics"] = "category_usage"
        if proposal.get("catalog") is not None:
            from .whitebox.adaptive_profile import normalize
            try:
                memo["catalog"] = normalize(domain, proposal["catalog"])
            except ValueError:
                gaps.append("样例资源清单不完整，请核对标题、资源称谓和每一行的名称、分类、描述。")
        elif domain == "reservation" and re.search(r"场馆|球场|琴房|工位|设备|器材|车辆|车位|实验室|摄影棚", request):
            gaps.append("尚未给出与项目匹配的预约资源清单，不能沿用默认会议室数据。")
    if kind == "static_web" and (backend or data == "shared"):
        gaps.append("独立网页无法保存多人共享的业务记录，请确认服务端职责。")
    if kind == "other" or (kind != "static_web" and domain not in PROFILES):
        gaps.append("当前执行器还没有覆盖这种工程的实现与验证。")
    if kind == "rest_api" and domain == "campus_expense":
        gaps.append("经费审批当前需结合页面与接口对账。")
    required_text = request
    if "boundary" in memo:
        # A generated brief may document a limitation ("不接入真实支付").
        # Never convert that disclaimer into an extra user requirement.
        required_text = "\n".join(part for part in re.split(r"[，,。；;\n]|但(?:是)?", user_text)
                                  if not re.search("无需|不要|不需要|不做|不含|不涉及|不接入|暂不", part))
    if kind in ("split_web", "rest_api") and re.search(
            r"(?:真实|正式|生产)(?:支付|转账|银行|打款|身份认证|登录)|必须(?:用|使用)\s*(?:Java|MySQL|Spring|Go|Node)", required_text, re.I):
        gaps.append("本地教学工程不支持该生产能力或强制技术栈。")
    if kind in ("split_web", "rest_api") and data != "shared":
        gaps.append("多人业务需要明确共享数据和持久化方案。")
    topic = proposal.get("research", "none")
    if topic not in ("forms", "domain", "none"):
        raise ValueError
    if kind in ("split_web", "rest_api") or topic == "domain" and domain in PROFILES:
        memo["research"] = "finance" if domain == "campus_expense" else domain
    elif topic == "forms":
        memo["research"] = "forms"
    elif topic == "domain" or re.search("联网调研|上网参考|搜索同类", request):
        gaps.append("请先确定可核实的同类产品资料，当前调研库没有匹配到来源。")
    changes = proposal.get("change_files", [])
    if changes:
        changes = _items(changes)
        if not set(changes) <= {"index.html", "style.css", "app.js"}:
            raise ValueError
        memo["change_files"] = changes
    project_templates.assess(memo, request if message is None else message, previous)
    if memo["unmet"]:
        return None, memo, "建议方案为" + reason + "\n\n暂未启动研发，需要先确认以下范围。\n" + "\n".join("- " + s for s in memo["unmet"])
    variant = "custom" if kind == "static_web" else "rest" if kind == "rest_api" else PROFILES[domain]
    return variant, memo, ""
