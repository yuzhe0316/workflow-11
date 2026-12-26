"""Human-readable design decisions, sealed with the project, never executable markup."""
from hashlib import sha256
from html import escape
import re

FILE = "UI-DESIGN.md"
PATH = "artifacts/" + FILE


def safe(value):
    line = " ".join(str(value).split())[:320]
    return escape(re.sub(r"([\\\[\]*_~|"+chr(96)+r"])", r"\\\1", line), quote=False)


def rules(state, css):
    spec = state.get("spec") or {}
    ui = spec.get("ui_design") or {}
    winter = ui.get("season") == "winter"
    domain = (state.get("architecture") or {}).get("domain")
    title = safe(state.get("title", "应用"))
    parts = [f"# {title} · 前端设计规约", "", "本规约约束桌面端页面、交互状态和视觉回归。"]
    if ui:
        parts += ["", "## 设计方向与取舍", "", "**"+safe(ui["name"])+"**　"+safe(ui["reason"])]
        if ui.get("edition") == "workspace-2":
            parts.append("Taste Mode 目录版本 " + safe(ui["release"]) + "。以下为本次选型与本地实现方向。")
            for ref in ui["references"]:
                parts.append("- " + safe(ref.get("name") or ref["id"]) + " · " + safe(ref["use"]))
        for ref in ui["references"]:
            key = ref.get("id", "")
            if re.fullmatch("[a-z0-9-]{1,100}", key):
                parts.append(f"- [{safe(ref['name'])}](https://taste-mode.com/site/{key}.md)　{safe(ref['use'])}")
        parts.append("\n参考基于 Taste Mode 公开目录中的名称和标签。插画与代码由本地组件提供。")

    parts += ["", "## 1. 核心配色方案", ""]
    if winter:
        parts += [
            "- 暖白底 #F7F5EE，顶部身份栏 #FFFEF9，时段表与核对面板 #FFFEFB。分隔线 #DDDCD2。",
            "- 正文 #19372E，次要说明 #566B62。松绿 #123F37 用于雪景横幅和选中日期，金色 #FFDF9C 标识星期。",
            "- 莓果红 #AD3143 用于选中时段与确认按钮。禁用按钮改用 #D8E3DA 底配 #4C6359 文字。",
        ]
    else:
        if ui:
            parts.append("- 主操作色 "+safe(ui["accent"])+"，用于焦点和选中状态。")
        names = {"ink":"正文", "muted":"辅助文字", "line":"分隔线", "quiet":"次要区域",
                 "rail":"侧栏", "accent":"强调", "blue":"主操作", "bg":"画布", "text":"正文"}
        tokens = dict(re.findall(r"--([\w-]+)\s*:\s*(#[\da-fA-F]{3,8})\b", css))
        parts.extend(f"- {names[key]} {tokens[key]}（--{key}）" for key in names if key in tokens)
        if not tokens or not names.keys() & tokens.keys():
            colors = list(dict.fromkeys(re.findall(r"#[a-fA-F0-9]{3,8}\b", css)))[:10]
            parts.append("沿用样式表中的色值组合 " + "、".join(colors) if colors else "使用系统前景与背景配色，确保文字可读。")
    parts += ["", "## 2. 字体与布局", ""]
    if winter:
        parts += [
            "- 字体按 Segoe UI、Microsoft YaHei UI、sans-serif 回退。正文 14px，日期数字 18px，标题 clamp(25px, 2.15vw, 32px)，数字等宽对齐。",
            "- 主框宽 min(1280px, 93%)，顶部 60px。横幅高 132–154px，雪景占右侧 49%，不得截断左侧标题。插画不响应点击。",
            "- 桌面宽度大于 1120px 时，左侧时段表占剩余空间，右侧核对区宽 clamp(270px, 24vw, 330px)，栏距 18px。七天等宽排列，每行八个时段。",
        ]
    else:
        if ui:
            parts.extend(["- "+safe(ui["typography"]), "- "+safe(ui["navigation"])])
        for prop in ("font-family", "font-size", "grid-template-columns", "max-width"):
            values = list(dict.fromkeys(re.findall(r"(?<![\w-])"+prop+r"\s*:\s*([^;{}]+)", css)))[:3]
            if values:
                parts.append("- "+prop+"　"+" / ".join(map(safe, values)))
        parts.append("- 标题、正文和辅助信息分级，长名称允许换行，窄桌面不得遮住主要操作。")
    parts += ["", "## 3. 组件与交互", ""]
    if winter:
        parts += [
            f"- 横幅圆角 16px，主面板 14px，日期 9px。时段按钮高度 {48 if spec.get('confirmation') else 36}px，选中态同步更新 aria-pressed，已占用项不可提交。",
            "- 先点空闲时段，再核对名称、位置和时间，最后确认。切换日期清空选择。取消前询问，取消成功后恢复可选状态。",
            "- 右侧仅列当前身份的记录。按钮与日期的键盘焦点始终可见，不以红绿颜色单独传达状态。",
        ]
        if spec.get("confirmation"):
            parts.append("- 每格两行，时间在上，空闲、已选、占用或本人状态在下。核对区展示名称、身份、分类、位置、日期与时段。放弃选择不写入，冲突后提示并刷新。")
        if (state.get("architecture") or {}).get("analytics")=="category_usage":
            parts.append("- 分类卡片圆角 10px，展示已占用 / 总量、百分比及进度条。点选分类同步筛选明细。")
    elif ui:
        parts += ["- "+safe(ui[k]) for k in ("charts","forms","feedback")]
    else:
        parts.append("- 导航项区分当前页。交互组件提供可见焦点、悬停和禁用状态，错误说明贴近输入位置。")
    if domain=="campus_expense":
        if ui.get("edition") == "workspace-2" and ui["layout"] == "studio":
            parts.append("- 深色侧栏配浅色画布，四块独立指标卡，首项深底突出。图表标题与绘图区以细线分隔。")
            if spec.get("finance_revision") == 3:
                parts.append("- 桌面登录页左侧表单、右侧校园插图，表单最大宽度 400px。示例身份列表与错误提示保留在表单内。")
        parts.append("- 金额保留两位小数。趋势、分类占比与预算下钻共用同一范围的已批支出，空数据不绘制虚构比例。")
    parts += ["", "## 4. Agent 执行守则", "",
              "1. 产品设计记录参考、取舍与业务约束。变更主色、布局或交互前更新规约和验收条款。",
              "2. 前端实现复用本地样式与资源。禁止引入未经核对的远程脚本、字体和跟踪代码。",
              "3. 验收时核对桌面视口、文字溢出、键盘焦点、空状态和操作反馈。失败须附复现路径，严禁用设计说明代替测试结果。"]
    if winter:
        parts.append("4. 在 1280px 与 1360px 检查无横向溢出。确认按钮文字对比度至少 4.5∶1，复核插画和配色；交付包解压后重跑。")
    return "\n".join(parts)+"\n"


def register(engine, state, stage, css):
    text = rules(state, css)
    return engine._artifact(state, stage, "doc", FILE, "前端设计规约", text,
                            "色彩、排版与布局、组件交互、Agent 执行守则")["sha256"]


def ensure(engine, state):
    workspace = engine._workspace(state)
    entries = {a["path"]:a for a in state["artifacts"]}
    expected = (state.get("spec") or {}).get("ui_rules_sha256")
    if expected or PATH in entries:
        if PATH not in entries or sha256((workspace / PATH).read_bytes()).hexdigest() != (expected or entries[PATH]["sha256"]):
            raise ValueError("前端设计规约缺失或与登记摘要不一致，停止打包。")
        return
    # Other workflows only know their actual CSS after coding. Never change sealed runs.
    styles = [k for k in entries if k.startswith("solution/") and k.endswith(".css")]
    if styles and any(k.startswith("solution/") and k.endswith(".html") for k in entries):
        css = "\n".join((workspace / k).read_text(encoding="utf8")[:160000] for k in styles[:5])
        register(engine, state, "release", css)
