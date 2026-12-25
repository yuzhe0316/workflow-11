"""Approved implementation and auditable claims for the campus expense profile."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = {
    **{f"frontend/{name}": ROOT / "frontend/finance_template" / name for name in ("index.html", "app.js", "style.css")},
    **{f"backend/{name}": ROOT / "workflow/finance" / name for name in ("server.py", "checks.py")},
}
REQUIREMENTS = [
    ("教师报销", "申请按分保存，模拟教师只能提交和查看本人申请与审计明细，可以看全校汇总，不能审批。越权、无效金额和超出预算的写入必须拒绝。"),
    ("预算与审批", "仅通过后计入支出。重复审批或并发争用不能造成重复扣减或超支。"),
    ("统计与明细", "月度趋势、支出类别和学院预算可下钻，审批后已批和可用金额与明细逐分对账。"),
    ("审计与持久化", "审批和审计在同一事务中。服务重启保留数据，审计写入失败整笔回滚。"),
]
SCOPE = "校园财务教学样板 · 六个学院 · 2026 年虚构数据 · 模拟角色 · 不连接真实支付或学校账户"
PALETTE = {"blue": "#235cf2", "indigo": "#5145cd", "ocean": "#006d9c"}
TITLES = ["报销需求与边界", "业务与架构设计", "冻结验收契约", "前后端任务编排", "设计与数据约束",
          "装配前端与服务", "接口与并发测试", "浏览器实测与对账", "交付证据复核", "解压与冷启动复验"]
BLUEPRINT = [
    ("T1", "SQLite 预算与审批接口", "后端", "backend/server.py", [], [1, 2, 4]),
    ("T2", "经费工作台与图表", "前端", "frontend/index.html · app.js · style.css", [], [1, 2, 3]),
    ("T3", "事务与并发断言", "测试", "backend/checks.py", ["T1"], [1, 2, 4]),
    ("T4", "接口回归", "接口测试", "临时数据库 · HTTP", ["T3"], [1, 2, 4]),
    ("T5", "浏览器对账", "验收", "审批前后差额与图表下钻", ["T2", "T4"], [1, 2, 3, 4]),
    ("T6", "证据复核", "复核", "核对本轮源码与实测记录", ["T5"], [1, 2, 3, 4]),
]
BRAND = "知衡"
FLOW = "教师发起 → 财务审批 → 预算与审计同事务更新 → 图表下钻"
API = ["GET /api/dashboard", "POST /api/claims", "POST /api/claims/{id}/decision"]
CONTROLS = ["教师和财务角色分离", "金额使用整数分", "审批和审计同事务", "图表与明细同源"]
TESTS = [
    (["test_origin_role_and_file_boundary", "test_validation_and_atomicity", "test_teacher_scope"], ["教师提交后", "超预算", "教师无审批入口", "教师仅读取"]),
    (["test_approve_and_audit", "test_reject_and_reason", "test_budget_race", "test_double_approval_race"], ["财务审批仅扣一次预算", "详情余额"]),
    (["test_seed"], ["趋势图按月", "类别与月份", "组合筛选下钻", "学院预算下钻", "审批后全校"]),
    (["test_reopen_database", "test_approve_and_audit"], ["审计流水", "原始报销单"]),
]
LAUNCHER = "启动财务.cmd"
GUIDE = """# 校园财务教学工程

需 Python 3.11 或更新版本。在 solution 目录运行 python backend/server.py，打开终端显示的本地地址。
Windows 可双击 启动财务.cmd。浏览器使用独立的 frontend，通过三个 JSON 接口访问 backend。
数据库首次运行自动建立，默认保存在用户目录 .heliu/campus-finance.sqlite3。
如需一次全新演示，运行 python backend/server.py --db rehearsal.sqlite3，使用一个尚不存在的文件名。
运行 python backend/checks.py 可在临时数据库中独立执行检查。

## 录屏建议

教师新建一笔教学材料报销，切换到财务角色审批。回到总览，核对已批支出增加额和预算余额减少额。
点击学院、月份和类别下钻，查看审批流水。再提交超预算金额，确认系统拦截。

使用虚构数据和模拟角色。没有真实身份认证、付款、发票查验和生产部署能力，勿录入真实财务信息。
"""
