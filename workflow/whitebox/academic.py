"""Academic product contract. The split-web execution and evidence gates are shared."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = {
    **{f"frontend/{name}": ROOT / "frontend/academic_template" / name for name in ("index.html", "app.js", "style.css")},
    **{f"backend/{name}": ROOT / "workflow/academic" / name for name in ("server.py", "checks.py")},
}
REQUIREMENTS = [
    ("学期课表与课程检索", "按课程搜索，已选门数、周课表和学分与数据库一致。"),
    ("选退课与冲突", "经确认后选退，名额和学分同步。拒绝满员、时间冲突和并发重复选课。"),
    ("成绩发布", "仅授课教师可录入合法分数，学生不能看到草稿。发布后可查且不能重复发布。"),
    ("事务与权限", "模拟角色隔离，审计写入失败必须回滚，重启后保留选课和成绩。"),
]
SCOPE = "教务系统教学样板 · 独立前端、Python API 与 SQLite · 角色与数据均为模拟"
BRAND = "教务系统"
PALETTE = ("indigo", "blue", "amber")
FLOW = "学生检索与选课 → 课表和学分联动 → 教师录入并发布 → 学生查询成绩"
API = ["GET /api/dashboard", "GET /api/courses?q=", "GET /api/timetable", "POST /api/courses/{id}/enroll",
       "POST /api/courses/{id}/drop", "POST /api/enrollments/{id}/grade", "POST /api/enrollments/{id}/publish"]
CONTROLS = ["同一学生不能选课冲突", "并发选课不超容量", "成绩草稿仅教师可见", "审计失败整笔回滚"]
TITLES = ["师生需求与边界", "同类产品与教务流程", "冻结教务验收契约", "编排选课与成绩任务", "角色与事务设计",
          "装配教务前后端", "权限与并发验证", "课表与发布实测", "逐项核对验收证据", "解压与冷启动复验"]
BLUEPRINT = [
    ("T1", "课表、选课与成绩接口", "后端", "backend/server.py", [], [1, 2, 3, 4]),
    ("T2", "课程与选退确认", "学生端", "frontend/index.html · app.js", ["T1"], [1, 2]),
    ("T3", "录入、发布与可见性", "教师端", "frontend/app.js · style.css", ["T1"], [3, 4]),
    ("T4", "容量、角色与事务断言", "接口测试", "backend/checks.py", ["T1"], [1, 2, 3, 4]),
    ("T5", "师生双视角回归", "验收", "选退前后学分与成绩可见性", ["T2", "T3", "T4"], [1, 2, 3, 4]),
    ("T6", "逐项复核", "复核", "核对契约、源码与实测记录", ["T5"], [1, 2, 3, 4]),
]
TESTS = [
    (["test_seed_and_timetable", "test_search"], ["课表", "课程检索"]),
    (["test_enroll_drop", "test_full_course", "test_schedule_conflict", "test_concurrent_selection"],
     ["容量校验", "冲突校验", "选课确认", "退选确认"]),
    (["test_grading_authorization", "test_private_draft", "test_publish_once"], ["成绩录入", "成绩发布", "成绩可见性"]),
    (["test_origin_and_roles", "test_audit_rollback", "test_restart"], ["成绩录入", "成绩可见性"]),
]
LAUNCHER = "启动教务.cmd"
GUIDE = """# 教务系统教学工程

在 Windows 中可双击 启动教务.cmd。也可进入 solution 目录运行 python backend/server.py。
需 Python 3.11 或以上版本，使用浏览器打开启动时显示的地址。前端通过 HTTP 访问后端。
数据默认保存在用户目录 .heliu/campus-academic.sqlite3。
如需全新数据，运行 python backend/server.py --db rehearsal.sqlite3，使用尚不存在的文件名。
在 solution 下运行 python backend/checks.py 可使用临时数据库复验接口、并发和权限。

## 如何验证

先核对本周课表和学分，在课程中心尝试满员课程 AR202 和冲突课程 PH201。
确认选修 CS301 后核对学分和名额，尝试退选再选。切到教师视角录入成绩草稿，
核对发布前学生看不到分数，发布后刷新学生端可查。具体检查记录在上级 artifacts 目录中。

仅限教学，角色为模拟，未对接学校真实认证、教务数据库或生产权限。请勿录入个人信息。
"""
