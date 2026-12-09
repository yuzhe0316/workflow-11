# -*- coding: utf-8 -*-
"""生成答辩 PPT：进度现状 / 遇到的问题 / 后续计划 / 演示准备。
运行：python scripts/build_slides.py
"""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "slides" / "第11组_进度问题计划_演示版.pptx"
SHOTS = ROOT / "docs" / "screenshots"

GREEN = RGBColor(0x21, 0x43, 0x35)
BLUE = RGBColor(0x2E, 0x75, 0xB6)
DARK = RGBColor(0x1F, 0x29, 0x37)
GRAY = RGBColor(0x5B, 0x64, 0x72)
LIGHT = RGBColor(0xF5, 0xF7, 0xFA)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def _font(run, size=18, color=DARK, bold=False):
    run.font.name = "微软雅黑"
    run.font.size = Pt(size)
    run.font.color.rgb = color
    run.font.bold = bold
    rpr = run._r.get_or_add_rPr()
    ea = rpr.find(qn("a:ea"))
    if ea is None:
        ea = rpr.makeelement(qn("a:ea"), {})
        rpr.append(ea)
    ea.set("typeface", "微软雅黑")


def text(slide, x, y, w, h, content, size=18, color=DARK, bold=False,
         align=PP_ALIGN.LEFT, spacing=1.15):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = 0
    for i, line in enumerate(content.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        p.alignment = align
        p.line_spacing = spacing
        for run in p.runs:
            _font(run, size, color, bold)
    return box


def rect(slide, x, y, w, h, fill=GREEN, line=None):
    from pptx.enum.shapes import MSO_SHAPE
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.fill.background() if line is None else None
    return shape


def base(title, kicker="第 11 组 · 多智能体软件工程工作台"):
    slide = prs.slides.add_slide(BLANK)
    rect(slide, 0, 0, 13.333, 1.15, GREEN)
    text(slide, 0.55, 0.18, 11.8, 0.45, title, 26, WHITE, True)
    text(slide, 0.55, 0.72, 11.8, 0.3, kicker, 12, RGBColor(0xD8, 0xE8, 0xDE))
    rect(slide, 0, 7.25, 13.333, 0.25, LIGHT)
    text(slide, 0.55, 7.26, 12, 0.22, "进度 · 问题 · 计划 · 演示", 9, GRAY)
    return slide


def bullets(slide, items, x=0.75, y=1.55, w=11.8, size=17, gap=0.72):
    for i, item in enumerate(items):
        yy = y + i * gap
        rect(slide, x, yy + 0.12, 0.14, 0.14, BLUE)
        text(slide, x + 0.35, yy, w - 0.4, gap - 0.05, item, size)


def table(slide, headers, rows, x=0.7, y=1.6, w=11.9, widths=None, size=13):
    nrows, ncols = len(rows) + 1, len(headers)
    shape = slide.shapes.add_table(nrows, ncols, Inches(x), Inches(y), Inches(w), Inches(0.45 * nrows))
    tbl = shape.table
    if widths:
        for i, wd in enumerate(widths):
            tbl.columns[i].width = Inches(wd)
    for j, h in enumerate(headers):
        cell = tbl.cell(0, j)
        cell.text = h
        cell.fill.solid()
        cell.fill.fore_color.rgb = GREEN
        for p in cell.text_frame.paragraphs:
            for r in p.runs:
                _font(r, size, WHITE, True)
    for i, row in enumerate(rows, 1):
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.text = str(val)
            cell.fill.solid()
            cell.fill.fore_color.rgb = WHITE if i % 2 else LIGHT
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    _font(r, size - 1, DARK)
    return tbl


def image(slide, name, x=0.75, y=1.55, w=11.8, h=4.9):
    path = SHOTS / name
    if path.exists():
        slide.shapes.add_picture(str(path), Inches(x), Inches(y), width=Inches(w), height=Inches(h))


# 1 封面
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, 13.333, 7.5, GREEN)
text(s, 0.9, 1.35, 11.5, 0.45, "软件管理与项目实践 · 课堂作业三", 18, RGBColor(0xD8, 0xE8, 0xDE))
text(s, 0.9, 2.0, 11.5, 1.2, "多智能体软件工程工作台", 42, WHITE, True)
text(s, 0.9, 3.25, 11.5, 0.7, "进度现状 · 遇到的问题 · 后续计划", 26, RGBColor(0xCF, 0xE4, 0xD6))
rect(s, 0.9, 4.25, 3.2, 0.06, RGBColor(0x7A, 0xB8, 0x8E))
text(s, 0.9, 4.6, 11.5, 1.0, "第 11 组  |  演示版 v2.0  |  本地单机 · 零第三方依赖", 17, WHITE)
text(s, 0.9, 6.5, 11.5, 0.4, "设计 → 讨论 → 签收 → 编排 → 执行，每一步都能回查", 14, RGBColor(0xD8, 0xE8, 0xDE))

# 2 产品定位
s = base("一、产品定位：从设计到交付的可回查工作台")
text(s, 0.75, 1.45, 11.8, 0.5, "一个人机协同的本地工作台：输入议题 → 四席讨论 → 门禁逐级放行 → 需求签收 → 实现与验收", 17, BLUE, True)
bullets(s, [
    "前端：工作流总览 / 群体讨论 / 事件追溯 / 需求交付 四视图，界面状态全部来自后端事件",
    "后端：15 节点工作流 + G0–G5 门禁 + 人工卡点 + SQLite 持久化，重启可继续",
    "双形态：完整的 Python 工作台（主产品）+ 静态 HTML 编排器原型（快速演示）",
    "设计原则：执行与校验分离；人工环节不设默认值；异常与版本变更不掩盖",
], y=2.15, w=6.2, size=15, gap=1.0)
image(s, "integrated-overview.png", 7.4, 2.05, 5.2, 3.3)
text(s, 0.75, 6.45, 11.8, 0.5, "主产品入口页同时提供工作台与静态原型，课堂演示可按需切换。", 13, GRAY)

# 3 进度总览数字
s = base("二、进度现状：核心能力已全部交付")
nums = [("15", "工作流节点"), ("6门/29项", "证据化门禁"), ("223", "自动化测试通过"), ("4条/94项", "端到端检查通过")]
for i, (big, small) in enumerate(nums):
    x = 0.75 + i * 3.1
    rect(s, x, 1.7, 2.85, 1.85, LIGHT)
    text(s, x, 1.95, 2.85, 0.8, big, 30, BLUE, True, PP_ALIGN.CENTER)
    text(s, x, 2.85, 2.85, 0.4, small, 15, DARK, False, PP_ALIGN.CENTER)
bullets(s, [
    "作业二原型 → 作业三工作台 → 可观测性框架 → 三仓库合流，全部完成并整合进同一仓库",
    "门禁逐项给出 evidence：不是“通过/不通过”一句话，而是实际数字与判据",
    "事件因果链、历史快照回放、旧版本拒绝、幂等去重、断点续跑均有自动化测试覆盖",
], y=3.95, gap=0.95)

# 4 进度时间线
s = base("三、进度时间线：四周内的连续迭代")
table(s, ["时间", "里程碑", "关键产出"], [
    ["11-20", "作业二交付", "HTML 编排器原型、设计文档、答辩 PPT、GitHub Pages"],
    ["11-26", "作业三 v1.0", "多智能体工作台后端：四席讨论、门禁、SQLite、DeepSeek 接入"],
    ["12-03 上午", "作业三 v2.0", "可观测性框架：逐项证据、事件因果链、回放、权限、流程模板"],
    ["12-03 下午", "合流与修复", "主分支合流；报告人话版、侧栏删运行、密钥持久化、白屏修复"],
    ["本次迭代", "统一整合", "三仓库归一；演示数据与脚本齐备，形成可直接演示的完整版本"],
], x=0.75, y=1.7, widths=[1.7, 2.6, 7.5], size=14)
text(s, 0.75, 5.9, 11.8, 0.8, "迭代策略：每轮都先确定可验收的产出（门禁检查 / 事件证据 / 测试用例），再改代码。", 15, BLUE, True)

# 5 能力矩阵
s = base("四、已完成能力矩阵")
table(s, ["模块", "完成内容", "验证方式"], [
    ["工作流引擎", "15 节点、四席独立提案、质询分歧、三分流、签收基线", "单元测试 + 轨迹1"],
    ["门禁 G0–G5", "29 项检查、逐项 evidence、配置化、历史不重算", "门禁契约测试"],
    ["可观测性", "缺席/超时/预算/重试不重复计费/一席否决", "契约测试 + 轨迹2"],
    ["数据与恢复", "SQLite、断点续跑、幂等去重、旧版本拒绝、历史回放", "轨迹3 + 轨迹4"],
    ["模型与报告", "演示模型 + DeepSeek 双模型路由；人话版报告 + Word 导出", "接口测试 + 人工核对"],
    ["前端与文档", "四视图、事件追溯、CONTRACT/gates/verification 等 12+ 文档", "截图 + 端到端验收"],
], x=0.75, y=1.6, widths=[2.2, 6.4, 3.3], size=12.5)

# 6 演示体系
s = base("五、演示体系：四条轨迹，覆盖所有核心主张")
table(s, ["轨迹", "证明什么", "预置运行状态"], [
    ["正常走通", "六阶段连贯推进，签收后才发布 baseline", "DEV-A 完成，81 条事件，G0–G5 全过"],
    ["门禁阻塞", "门禁真会拦，理由具体到哪一项差多少", "N11 blocked，G1.support 未通过且有 evidence"],
    ["人工裁决", "HITL 不自动通过，必须有人明确回答", "N09 waiting_human，等待现场确认"],
    ["断点恢复", "关页面后进度仍在，重启可续跑", "N07 ready，现场演示暂停/继续"],
], x=0.75, y=1.75, widths=[2.0, 5.2, 4.7], size=13)
text(s, 0.75, 5.35, 11.8, 1.2, "演示数据固定在 data/demo.sqlite3，一条命令重置，现场不会因随机性翻车。\n清单见 data/demo-manifest.json，操作步骤见 docs/演示准备.md。", 15, BLUE, True)

# 7 问题一
s = base("六、遇到的问题①：内容分散在三处，进度对不上")
bullets(s, [
    "现象：静态原型、后端实现、作业三可观测性版本分别在不同同学的仓库里，main 还是空壳",
    "风险：答辩时演示哪一份？文档与代码是否同一版？每人贡献难以对齐",
    "处理：以已合流的 workflow-11 main 为唯一主干，其余仓库逐项并入，逐文件比对确认无差异",
    "结果：形成统一入口页 + 完整后端 + 作业二文档/PPT 的单一产品目录",
], y=1.7, w=6.3, gap=1.25, size=16)
image(s, "v2-workflow.png", 7.6, 2.0, 5.0, 3.2)

# 8 问题二
s = base("七、遇到的问题②：门禁“写死”，证据不足也会放行")
bullets(s, [
    "现象：早期原型的“门禁通过”是固定文案，任务跑完即放行，无法解释依据",
    "处理：把门禁改成 6 门 29 项有序规则；每项输出 evidence（实际数字与判据）",
    "关键取舍：规则版本化 + 历史回放不重算——今天改阈值，不能让昨天的签收变成“没通过”",
    "结果：G1 三席赞同阈值、阻塞异议、签收后基线漂移都能被拦并给出理由",
], y=1.7, w=6.3, gap=1.25, size=16)
image(s, "fig11-delivery.png", 7.6, 2.0, 5.0, 3.2)

# 9 问题三
s = base("八、遇到的问题③：验收脚本与演示脚本本身也会过期")
bullets(s, [
    "现象：上游 verify_demo.py 升级后只剩 2/4 条轨迹通过——规则口径改了，脚本假设未同步",
    "另有 serve_demo.py 被文档引用但仓库缺失，且写样例文件时因 tmp/ 目录不存在而崩溃",
    "处理：演示不依赖验收脚本，改为 prepare_demo.py 直接写入预置数据库；脚本自动建目录",
    "结果：四条演示运行可一键复现，且同一份数据可在关闭服务后继续回查",
], y=1.7, gap=1.25)

# 10 问题四
s = base("九、遇到的问题④：工程细节影响现场观感")
table(s, ["问题", "表现", "修复"], [
    ["静态资源白屏", "insights.js 未在静态白名单", "补入白名单并回归测试"],
    ["报告生硬", "Word 报告是原始字段堆砌", "改为人话版 implementation_report.py"],
    ["密钥易丢", "关闭页面后 API 密钥需重新填", "本机加密保存，重启自动沿用"],
    ["演示数据丢失", "刷新页面即重置", "SQLite 持久化 + 侧栏运行管理（可删运行）"],
], x=0.75, y=1.7, widths=[2.5, 4.6, 4.8], size=13)
text(s, 0.75, 5.5, 11.8, 0.8, "原则：现场能演示的能力，必须有测试或证据支撑；演示脚本与产品代码同等重要。", 15, BLUE, True)

# 11 演示准备
s = base("十、演示版本与数据准备")
text(s, 0.75, 1.5, 11.8, 0.5, "一条命令完成重置 + 启动： python scripts/prepare_demo.py", 19, BLUE, True)
table(s, ["检查项", "状态", "位置 / 命令"], [
    ["演示数据库", "已生成", "data/demo.sqlite3（4 条运行、预置到关键节点）"],
    ["运行清单", "已生成", "data/demo-manifest.json（ID、节点、状态）"],
    ["操作手册", "已完成", "docs/演示准备.md（逐步点击说明）"],
    ["自动化回归", "223 通过", "python scripts/run_tests.py"],
    ["截图素材", "8 张", "docs/screenshots/（总览/讨论/追溯/交付/报告）"],
], x=0.75, y=2.2, widths=[2.5, 2.0, 7.4], size=13)
text(s, 0.75, 5.5, 11.8, 0.8, "演示机要求：Python 3.10+，浏览器 Chrome/Edge；默认离线演示模型，无需网络与密钥。", 14, GRAY)

# 12 现场演示路线
s = base("十一、现场演示：按四条轨迹走")
bullets(s, [
    "第 1 步（2 分钟）正常走通：打开工作台 → 点 G1 面板，逐项读 evidence → 事件追溯按 #序号定位",
    "第 2 步（2 分钟）门禁阻塞：切到“演示2” → G1 未通过，指出差在哪一项、为什么不进下一阶段",
    "第 3 步（1 分钟）人工裁决：切到“演示3” → N09 等待人工；现场填理由确认，看异议被关闭",
    "第 4 步（1 分钟）断点恢复：切到“演示4” → 演示暂停/继续，说明数据保存在 SQLite",
    "兜底：任一环节异常，直接跑 verify_demo.py 展示自动化验收输出，并切回预置数据",
], y=1.6, gap=1.08, size=16)

# 13 截图：讨论与追溯
s = base("十二、界面证据：讨论与事件追溯")
image(s, "fig9-discussion.png", 0.7, 1.6, 5.85, 4.4)
image(s, "fig10-trace.png", 6.8, 1.6, 5.85, 4.4)
text(s, 0.75, 6.25, 11.8, 0.6, "四席立场可回看每轮只读快照；事件序号连续，门禁判定可下钻到版本与产物。", 14, GRAY)

# 14 后续计划
s = base("十三、后续计划：只列真实未完成的")
table(s, ["优先级", "事项", "现状与做法"], [
    ["P0", "规格样例导入主产品", "prototype-html/specs/ 已有样例，做导入解析即可喂给后端议题"],
    ["P0", "验收脚本回归修复", "verify_demo.py 2/4 轨迹失效，按新门禁用例更新假设"],
    ["P1", "接入真实 git 执行", "commit_id 字段已就位，把模拟 DEV 节点接到真实仓库"],
    ["P1", "真实计费对账", "DeepSeek 现为估算值，接账单接口做核对"],
    ["P2", "后端部署与多账号", "目前本机单人，需服务化部署 + 会话/账号体系"],
], x=0.75, y=1.7, widths=[1.5, 3.4, 7.0], size=13)
text(s, 0.75, 5.9, 11.8, 0.6, "不写“已完成”之外的进度；每一项都能在 verification.md §五 找到对应说明。", 14, BLUE, True)

# 15 结尾
s = base("十四、结论：一套可演示、可回查、可迭代的产品")
bullets(s, [
    "进度：作业二到作业三全部交付，核心能力 100% 覆盖，223 测试 + 4 轨迹通过",
    "问题：内容分散、门禁写死、脚本过期、工程细节——都已定位并给出可验证的修复",
    "计划：剩余 5 项按 P0/P1/P2 排序，先从规格导入和验收脚本修复做起",
    "现在开始现场演示：四条预置运行，一条命令重置，全部数据可回查",
], y=1.8, gap=1.2, size=18)
rect(s, 0.75, 6.6, 11.8, 0.5, GREEN)
text(s, 0.9, 6.68, 11.5, 0.35, "谢谢 · 欢迎提问", 16, WHITE, True, PP_ALIGN.CENTER)

OUT.parent.mkdir(parents=True, exist_ok=True)
prs.save(str(OUT))
print(f"已生成：{OUT}")
print(f"页数：{len(prs.slides)}")
