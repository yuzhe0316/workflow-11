"""校园经费教学样板 V5。支持四角色大额二级复核、预算预警调剂与交叉对账报表。仅用于本机虚构数据。"""
import argparse
from contextlib import closing, contextmanager
import csv
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit


TODAY = "2026-12-18"
TEACHER = "沈予安"
TEACHERS = {"teacher": TEACHER, "teacher2": "唐文嘉"}
DEMO_PASSWORDS = {
    "teacher": "teach-01",
    "teacher2": "teach-02",
    "finance": "audit-01",
    "director": "lead-01",
}
LARGE_THRESHOLD = 1_000_000  # ¥10,000.00（分），达到此门槛需财务复核主管终审
WARN_PCT = 75
DANGER_PCT = 85
SESSION_COOKIE = "heliu_finance"
SESSION_TTL = 3600
SESSION_LOCK = Lock()
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
ASSETS = {"index.html": "text/html", "style.css": "text/css", "app.js": "text/javascript"}
STATUS_LABELS = {
    "pending": "待初审",
    "review_l2": "待终审",
    "approved": "已通过",
    "rejected": "已驳回",
    "withdrawn": "已撤回",
}
# 年度预算（分）、样本已批占比（%）、虚构申请人。
COLLEGES = (
    ("engineering", "工学院", 124_000_000, 76, ("唐文嘉", TEACHER, "林知秋")),
    ("science", "理学院", 98_000_000, 69, ("江月白", "杨文竹", "赵青禾")),
    ("business", "经管学院", 84_000_000, 63, ("叶安琪", "许一帆", "谢怀远")),
    ("arts", "人文学院", 71_000_000, 58, ("方雨桐", "白若兰", "俞明泽")),
    ("design", "设计学院", 86_000_000, 81, ("顾清妍", "任亦航", "俞思齐")),
    ("education", "教育学院", 65_000_000, 67, ("吴芷晴", "陆嘉言", "陶新宇")),
)
TITLES = {
    "教学材料": ("课程资源与实验材料采购", "专业课程配套教具更新"),
    "科研设备": ("研究中心设备维保", "研究平台采集设备采购"),
    "差旅交通": ("校外联合调研差旅", "实训基地往返交通"),
    "学术交流": ("青年教师学术论坛", "跨校研究工作坊会务"),
    "办公耗材": ("教学中心打印耗材", "院系档案归集用品"),
    "学生实践": ("学生创新项目材料", "校企联合实践周"),
}
NOTES_TEMPLATES = {
    "教学材料": "含教学讲义印制、实验耗材与课程配套清单。",
    "科研设备": "附设备维保记录及验收单，按年度采购计划列支。",
    "差旅交通": "往返高铁及市内交通票据齐全，已附出差审批单。",
    "学术交流": "会议注册费与资料费，已附会议通知及参会证明。",
    "办公耗材": "日常打印硒鼓、复印纸及归档耗材入库清单。",
    "学生实践": "本科实践教学分组材料费，按课程教学大纲核定。",
}


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@contextmanager
def transaction(path, *, write=False):
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        # 先取得写锁再读取余额，避免两个审批同时使用同一笔可用额度。
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn


def audit(conn, claim_id, action, actor, timestamp):
    conn.execute("INSERT INTO audit(claim_id,action,actor,time) VALUES(?,?,?,?)",
                 (claim_id, action, actor, timestamp))


def seed(conn):
    """按月分配各院全年已批额，末笔使用差额，避免浮点和舍入误差。"""
    rows = []
    categories = list(TITLES)
    for i, (department, name, budget, percent, staff) in enumerate(COLLEGES):
        conn.execute("INSERT INTO departments VALUES(?,?,?)", (department, name, budget))
        for month, weight in enumerate((5, 3, 11, 8, 9, 13, 5, 3, 10, 11, 16, 6), 1):
            total = budget * percent * weight // 10000
            first = total * (56 + (month * 7 + i) % 16) // 100
            for part, amount in enumerate((first, total - first)):
                category = categories[(i + month + part * 2) % len(categories)]
                day = 1 + (i + month) % 6 + part * 8
                rows.append((f"2026-{month:02d}-{day:02d}", department, staff[(month + part) % 3],
                             category, TITLES[category][part], amount, "approved", "",
                             NOTES_TEMPLATES[category]))
        category = categories[i]
        rows.append((f"2026-{6 + i:02d}-22", department, staff[2], category, TITLES[category][1],
                     325_000 + 19_000 * i, "rejected", "请在报销事由中补充项目名称和对应课程。",
                     NOTES_TEMPLATES[category]))
        rows.append((f"2026-12-{12 + i}", department, staff[1], category, TITLES[category][0],
                     (2_865_000, 1_230_000, 386_050, 629_000, 182_600, 879_000)[i], "pending", "",
                     NOTES_TEMPLATES[category]))
    for seq, row in enumerate(sorted(rows), 1):
        date, dept, applicant, category, title, amount, status, reason, notes = row
        invoice_no = f"FP-2026-{seq:04d}" if status in ("approved", "pending", "review_l2") else ""
        claim_id = conn.execute(
            "INSERT INTO claims(date,department,applicant,category,title,amount,status,reason,invoice_no,notes,revision) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,1)",
            (date, dept, applicant, category, title, amount, status, reason, invoice_no, notes),
        ).lastrowid
        audit(conn, claim_id, "提交申请", applicant, date + " 09:20:00")
        if status != "pending":
            action = "审核通过" if status == "approved" else "驳回申请"
            audit(conn, claim_id, action, "财务审核员", date + " 15:40:00")


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, write=True) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS departments (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, budget INTEGER NOT NULL CHECK(budget > 0))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY, department TEXT NOT NULL REFERENCES departments(id),
            applicant TEXT NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL,
            amount INTEGER NOT NULL CHECK(typeof(amount)='integer' AND amount > 0),
            date TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','review_l2','approved','rejected','withdrawn')),
            reason TEXT NOT NULL DEFAULT '',
            invoice_no TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 1 CHECK(revision >= 1))""")
        conn.execute("CREATE INDEX IF NOT EXISTS budget_usage ON claims(department,status)")
        conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS active_invoice_no
            ON claims(invoice_no) WHERE invoice_no <> '' AND status IN ('pending','review_l2','approved')""")
        conn.execute("""CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL REFERENCES claims(id),
            action TEXT NOT NULL, actor TEXT NOT NULL, time TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS adjustments (
            id INTEGER PRIMARY KEY,
            department TEXT NOT NULL REFERENCES departments(id),
            delta INTEGER NOT NULL CHECK(typeof(delta)='integer' AND delta <> 0),
            before_budget INTEGER NOT NULL,
            after_budget INTEGER NOT NULL CHECK(after_budget > 0),
            reason TEXT NOT NULL,
            actor TEXT NOT NULL,
            time TEXT NOT NULL)""")
        if not conn.execute("SELECT 1 FROM departments LIMIT 1").fetchone():
            seed(conn)


def dashboard(path, role):
    if role not in TEACHERS and role not in ("finance", "director"):
        raise RequestError(403, "请选择有效的模拟身份。")
    with transaction(path) as conn:
        result = {
            "departments": [dict(row) for row in conn.execute("SELECT * FROM departments ORDER BY rowid")],
            "categories": list(TITLES),
            "adjustments": [dict(row) for row in conn.execute("SELECT * FROM adjustments ORDER BY id DESC")],
            "policy": {"large_threshold": LARGE_THRESHOLD, "warn_pct": WARN_PCT, "danger_pct": DANGER_PCT},
        }
        if role in TEACHERS:
            identity = (TEACHERS[role],)
            result["claims"] = [dict(row) for row in conn.execute(
                "SELECT * FROM claims WHERE applicant=? ORDER BY date DESC, id DESC", identity)]
            result["audit"] = [dict(row) for row in conn.execute(
                """SELECT a.* FROM audit a JOIN claims c ON c.id=a.claim_id
                   WHERE c.applicant=? ORDER BY a.time DESC, a.id DESC""", identity)]
            # 全校预算与本人台账取自同一快照，图表仅接收分组后的金额和笔数。
            result["totals"] = [dict(row) for row in conn.execute(
                """SELECT department, category, substr(date,1,7)||'-01' AS date, status,
                          SUM(amount) AS amount, COUNT(*) AS count
                   FROM claims GROUP BY department, category, substr(date,1,7), status
                   ORDER BY department, category, date, status""")]
        else:
            result["claims"] = [dict(row) for row in conn.execute("SELECT * FROM claims ORDER BY date DESC, id DESC")]
            result["audit"] = [dict(row) for row in conn.execute("SELECT * FROM audit ORDER BY time DESC, id DESC")]
        return result


def text(value, label, limit, *, optional=False, multiline=False):
    if not isinstance(value, str):
        raise RequestError(400, f"{label}须为文字。")
    value = value.strip()
    if not value and not optional:
        raise RequestError(400, f"请填写{label}。")
    if multiline:
        value = value.replace("\r\n", "\n")
    if len(value) > limit or any(not ch.isprintable() and not (multiline and ch == "\n") for ch in value):
        raise RequestError(400, f"请检查{label}是否超过 {limit} 字或含有无效字符。")
    return value


def normalize_invoice(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RequestError(400, "发票号码须为文字。")
    cleaned = value.strip().upper()
    if not cleaned:
        return ""
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{3,31}", cleaned):
        raise RequestError(400, "发票号码须为 4 至 32 位字母、数字或连字符。")
    return cleaned


def ensure_invoice_available(conn, invoice_no, *, exclude_id=None):
    if not invoice_no:
        return
    if exclude_id is None:
        hit = conn.execute(
            "SELECT id FROM claims WHERE invoice_no=? AND status IN ('pending','review_l2','approved') LIMIT 1",
            (invoice_no,),
        ).fetchone()
    else:
        hit = conn.execute(
            "SELECT id FROM claims WHERE invoice_no=? AND status IN ('pending','review_l2','approved') AND id<>? LIMIT 1",
            (invoice_no, exclude_id),
        ).fetchone()
    if hit:
        raise RequestError(409, f"发票号码 {invoice_no} 已被报销单 BX{hit['id']:06d} 占用，不能重复报销。")


def ensure_balance(conn, department, amount):
    row = conn.execute("SELECT name, budget FROM departments WHERE id=?", (department,)).fetchone()
    if not row:
        raise RequestError(400, "请选择有效学院。")
    spent = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM claims WHERE department=? AND status='approved'", (department,)
    ).fetchone()[0]
    if amount > row["budget"] - spent:
        raise RequestError(409, f"{row['name']}该笔申请超过学院年度可用预算。")


def change(path, role, data, claim_id=None):
    if claim_id is None and role not in TEACHERS:
        raise RequestError(403, "请切换到教师角色申报。")
    if claim_id is not None and role != "finance":
        raise RequestError(403, "初审仅可由财务审核员操作。")
    with transaction(path, write=True) as conn:
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        if claim_id is None:
            allowed = {"department", "applicant", "category", "title", "amount", "invoice_no", "notes"}
            required = {"department", "applicant", "category", "title", "amount"}
            if not required <= set(data) or set(data) - allowed:
                raise RequestError(400, "请仅提交学院、申请人、分类、事项、金额及可选发票号与费用说明。")
            department = text(data["department"], "学院", 40)
            applicant = text(data["applicant"], "申请人", 30)
            if applicant != TEACHERS[role]:
                raise RequestError(403, "教师只能以当前模拟身份提交本人报销。")
            category = text(data["category"], "分类", 30)
            title = text(data["title"], "事项", 100)
            invoice_no = normalize_invoice(data.get("invoice_no", ""))
            notes = text(data.get("notes", ""), "费用说明", 300, optional=True, multiline=True)
            amount = data["amount"]
            if category not in TITLES:
                raise RequestError(400, "请选择有效经费分类。")
            if type(amount) is not int or amount <= 0:
                raise RequestError(400, "金额必须为正整数，单位为分。")
            ensure_invoice_available(conn, invoice_no)
            ensure_balance(conn, department, amount)
            claim_id = conn.execute(
                "INSERT INTO claims(department,applicant,category,title,amount,date,status,invoice_no,notes,revision) "
                "VALUES(?,?,?,?,?,?,'pending',?,?,1)",
                (department, applicant, category, title, amount, TODAY, invoice_no, notes),
            ).lastrowid
            audit(conn, claim_id, "提交申请", applicant, now)
        else:
            decision = data.get("decision")
            if set(data) - {"decision", "reason"} or decision not in ("approved", "rejected"):
                raise RequestError(400, "请选择通过或驳回。")
            reason = text(data.get("reason", ""), "审核原因", 200, optional=decision == "approved", multiline=True)
            claim = conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
            if not claim:
                raise RequestError(404, "申请不存在。")
            if claim["status"] != "pending":
                raise RequestError(409, "这笔申请已处理，请刷新后查看。")
            if decision == "approved":
                ensure_balance(conn, claim["department"], claim["amount"])
                if claim["amount"] >= LARGE_THRESHOLD:
                    next_status = "review_l2"
                    action = "初审通过待终审"
                else:
                    next_status = "approved"
                    action = "审核通过"
            else:
                next_status = "rejected"
                action = "驳回申请"
            conn.execute("UPDATE claims SET status=?,reason=? WHERE id=?", (next_status, reason, claim_id))
            audit(conn, claim_id, action, "财务审核员", now)
        return dict(conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())


def final_decide(path, role, claim_id, data):
    if role != "director":
        raise RequestError(403, "大额报销终审仅可由财务复核主管操作。")
    decision = data.get("decision")
    if set(data) - {"decision", "reason"} or decision not in ("approved", "rejected"):
        raise RequestError(400, "终审请选择通过或驳回。")
    reason = text(data.get("reason", ""), "终审意见", 200, optional=decision == "approved", multiline=True)
    with transaction(path, write=True) as conn:
        claim = conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if not claim:
            raise RequestError(404, "申请不存在。")
        if claim["status"] != "review_l2":
            raise RequestError(409, "仅已完成财务初审的待终审申请可执行主管终审。")
        if decision == "approved":
            ensure_balance(conn, claim["department"], claim["amount"])
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        conn.execute("UPDATE claims SET status=?, reason=? WHERE id=?", (decision, reason, claim_id))
        action = "主管终审通过" if decision == "approved" else "主管终审驳回"
        audit(conn, claim_id, action, "财务复核主管", now)
        return dict(conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())


def withdraw_claim(path, role, claim_id, data):
    if role not in TEACHERS:
        raise RequestError(403, "仅报销申请人本人可撤回待审申请。")
    if set(data) - {"reason"}:
        raise RequestError(400, "撤回请求仅支持可选的撤回说明。")
    reason = text(data.get("reason", ""), "撤回说明", 200, optional=True, multiline=True)
    with transaction(path, write=True) as conn:
        claim = conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if not claim:
            raise RequestError(404, "申请不存在。")
        if claim["applicant"] != TEACHERS[role]:
            raise RequestError(403, "只能撤回本人提交的报销申请。")
        if claim["status"] != "pending":
            raise RequestError(409, "这笔申请当前不是待初审状态，无法撤回。")
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        conn.execute("UPDATE claims SET status='withdrawn', reason=? WHERE id=?", (reason, claim_id))
        audit(conn, claim_id, "撤回申请", TEACHERS[role], now)
        return dict(conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())


def resubmit_claim(path, role, claim_id, data):
    if role not in TEACHERS:
        raise RequestError(403, "仅报销申请人本人可修改并重新提交。")
    allowed = {"department", "category", "title", "amount", "invoice_no", "notes"}
    required = {"department", "category", "title", "amount"}
    if not required <= set(data) or set(data) - allowed:
        raise RequestError(400, "请提交学院、分类、事项、金额及可选发票号与费用说明。")
    department = text(data["department"], "学院", 40)
    category = text(data["category"], "分类", 30)
    title = text(data["title"], "事项", 100)
    invoice_no = normalize_invoice(data.get("invoice_no", ""))
    notes = text(data.get("notes", ""), "费用说明", 300, optional=True, multiline=True)
    amount = data["amount"]
    if category not in TITLES:
        raise RequestError(400, "请选择有效经费分类。")
    if type(amount) is not int or amount <= 0:
        raise RequestError(400, "金额必须为正整数，单位为分。")
    with transaction(path, write=True) as conn:
        claim = conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if not claim:
            raise RequestError(404, "申请不存在。")
        if claim["applicant"] != TEACHERS[role]:
            raise RequestError(403, "只能重新提交本人的报销申请。")
        if claim["status"] not in ("rejected", "withdrawn"):
            raise RequestError(409, "仅已驳回或已撤回的申请支持修改重提。")
        ensure_invoice_available(conn, invoice_no, exclude_id=claim_id)
        ensure_balance(conn, department, amount)
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        conn.execute(
            "UPDATE claims SET department=?, category=?, title=?, amount=?, invoice_no=?, notes=?, "
            "date=?, status='pending', reason='', revision=revision+1 WHERE id=?",
            (department, category, title, amount, invoice_no, notes, TODAY, claim_id),
        )
        audit(conn, claim_id, "修改重提", TEACHERS[role], now)
        return dict(conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())


def batch_decide(path, role, data):
    if role != "finance":
        raise RequestError(403, "仅财务审核员可执行批量审批。")
    if set(data) - {"ids", "decision", "reason"} or "ids" not in data or "decision" not in data:
        raise RequestError(400, "请提交报销单编号列表和审批结论。")
    ids = data["ids"]
    decision = data["decision"]
    if decision not in ("approved", "rejected"):
        raise RequestError(400, "批量审批结论仅支持通过或驳回。")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 50 or any(type(i) is not int or i <= 0 for i in ids):
        raise RequestError(400, "请选择 1 至 50 笔有效的报销单。")
    if len(set(ids)) != len(ids):
        raise RequestError(400, "批量审批列表中存在重复单号。")
    reason = text(data.get("reason", ""), "批量审批意见", 200, optional=decision == "approved", multiline=True)
    with transaction(path, write=True) as conn:
        placeholders = ",".join("?" for _ in ids)
        rows = {row["id"]: dict(row) for row in conn.execute(f"SELECT * FROM claims WHERE id IN ({placeholders})", ids)}
        missing = [i for i in ids if i not in rows]
        if missing:
            raise RequestError(404, f"报销单 BX{missing[0]:06d} 不存在。")
        non_pending = [i for i in ids if rows[i]["status"] != "pending"]
        if non_pending:
            raise RequestError(409, f"报销单 BX{non_pending[0]:06d} 已处理，整批审批已取消。")
        if decision == "approved":
            immediate = {}
            escalated = {}
            for i in ids:
                c = rows[i]
                if c["amount"] >= LARGE_THRESHOLD:
                    escalated.setdefault(c["department"], []).append(c["amount"])
                else:
                    immediate[c["department"]] = immediate.get(c["department"], 0) + c["amount"]
            for dept in set(immediate) | set(escalated):
                dept_row = conn.execute("SELECT name, budget FROM departments WHERE id=?", (dept,)).fetchone()
                spent = conn.execute(
                    "SELECT COALESCE(SUM(amount),0) FROM claims WHERE department=? AND status='approved'", (dept,)
                ).fetchone()[0]
                avail = dept_row["budget"] - spent
                imm_sum = immediate.get(dept, 0)
                if imm_sum > avail:
                    raise RequestError(409, f"{dept_row['name']}批量审批合计超出年度可用预算，已整批回滚。")
                left_after = avail - imm_sum
                if any(amt > left_after for amt in escalated.get(dept, [])):
                    raise RequestError(409, f"{dept_row['name']}批量待终审大额报销超出剩余预算，已整批回滚。")
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        updated = []
        approved_count = 0
        escalated_count = 0
        for i in ids:
            c = rows[i]
            if decision == "approved" and c["amount"] >= LARGE_THRESHOLD:
                next_status, action = "review_l2", "批量初审待终审"
                escalated_count += 1
            elif decision == "approved":
                next_status, action = "approved", "批量通过"
                approved_count += 1
            else:
                next_status, action = "rejected", "批量驳回"
            conn.execute("UPDATE claims SET status=?, reason=? WHERE id=?", (next_status, reason, i))
            audit(conn, i, action, "财务审核员", now)
            updated.append(dict(conn.execute("SELECT * FROM claims WHERE id=?", (i,)).fetchone()))
        return {
            "decision": decision,
            "count": len(updated),
            "approved_count": approved_count,
            "escalated_count": escalated_count,
            "total_amount": sum(c["amount"] for c in updated),
            "claims": updated,
        }


def adjust_budget(path, role, data):
    if role != "director":
        raise RequestError(403, "学院年度预算调剂仅可由财务复核主管操作。")
    if set(data) != {"department", "delta", "reason"}:
        raise RequestError(400, "请提交学院、调剂金额（分）和调剂说明。")
    department = text(data["department"], "学院", 40)
    reason = text(data["reason"], "调剂说明", 200, multiline=True)
    delta = data["delta"]
    if type(delta) is not int or delta == 0 or abs(delta) > 500_000_000:
        raise RequestError(400, "调剂金额必须为非零整数分，单次不超过 500 万元。")
    with transaction(path, write=True) as conn:
        row = conn.execute("SELECT id, name, budget FROM departments WHERE id=?", (department,)).fetchone()
        if not row:
            raise RequestError(400, "请选择有效学院。")
        spent = conn.execute(
            "SELECT COALESCE(SUM(amount),0) FROM claims WHERE department=? AND status='approved'", (department,)
        ).fetchone()[0]
        before = row["budget"]
        after = before + delta
        if after <= 0 or after < spent:
            raise RequestError(
                409,
                f"调减后预算（¥{after / 100:,.2f}）不能低于{row['name']}当前已批支出总额（¥{spent / 100:,.2f}）。",
            )
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        conn.execute("UPDATE departments SET budget=? WHERE id=?", (after, department))
        adj_id = conn.execute(
            "INSERT INTO adjustments(department,delta,before_budget,after_budget,reason,actor,time) "
            "VALUES(?,?,?,?,?,?,?)",
            (department, delta, before, after, reason, "财务复核主管", now),
        ).lastrowid
        return {
            "adjustment": dict(conn.execute("SELECT * FROM adjustments WHERE id=?", (adj_id,)).fetchone()),
            "department": dict(conn.execute("SELECT * FROM departments WHERE id=?", (department,)).fetchone()),
        }


def csv_safe(value):
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def export_claims_csv(path, role, query_string):
    if role not in TEACHERS and role not in ("finance", "director"):
        raise RequestError(403, "请选择有效的模拟身份。")
    params = parse_qs(query_string, keep_blank_values=False)
    dept = (params.get("department") or [""])[0].strip()
    category = (params.get("category") or [""])[0].strip()
    status_filter = (params.get("status") or [""])[0].strip()
    month_raw = (params.get("month") or [""])[0].strip()
    cumulative = (params.get("cumulative") or [""])[0].strip().lower() in ("1", "true", "yes")
    keyword = (params.get("q") or [""])[0].strip().lower()
    month = int(month_raw) if re.fullmatch(r"(?:[1-9]|1[0-2])", month_raw) else 0
    with transaction(path) as conn:
        dept_names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM departments")}
        if role in TEACHERS:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM claims WHERE applicant=? ORDER BY date DESC, id DESC", (TEACHERS[role],))]
        else:
            rows = [dict(r) for r in conn.execute("SELECT * FROM claims ORDER BY date DESC, id DESC")]
    filtered = []
    for c in rows:
        if dept and c["department"] != dept:
            continue
        if category and c["category"] != category:
            continue
        if status_filter and c["status"] != status_filter:
            continue
        if month:
            cm = int(c["date"][5:7])
            if (cm > month) if cumulative else (cm != month):
                continue
        if keyword:
            hay = f"bx{c['id']:06d} {c['applicant']} {c['title']} {c['invoice_no']}".lower()
            if keyword not in hay:
                continue
        filtered.append(c)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["报销单号", "申请日期", "学院", "申请人", "费用类型", "报销事由",
                     "发票号", "修订版本", "金额(元)", "状态", "审批意见", "费用说明"])
    for c in filtered:
        writer.writerow([
            f"BX{c['id']:06d}",
            c["date"],
            csv_safe(dept_names.get(c["department"], c["department"])),
            csv_safe(c["applicant"]),
            csv_safe(c["category"]),
            csv_safe(c["title"]),
            csv_safe(c["invoice_no"]),
            f"V{c['revision']}",
            f"{c['amount'] / 100:.2f}",
            STATUS_LABELS.get(c["status"], c["status"]),
            csv_safe(c["reason"]),
            csv_safe(c["notes"]),
        ])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_summary_csv(path, role):
    if role not in TEACHERS and role not in ("finance", "director"):
        raise RequestError(403, "请选择有效的模拟身份。")
    categories = list(TITLES)
    with transaction(path) as conn:
        depts = [dict(r) for r in conn.execute("SELECT * FROM departments ORDER BY rowid")]
        matrix = {}
        for row in conn.execute(
            "SELECT department, category, SUM(amount) AS total FROM claims "
            "WHERE status='approved' GROUP BY department, category"
        ):
            matrix[(row["department"], row["category"])] = row["total"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["学院", "年度预算(元)", *[f"{c}(元)" for c in categories],
                     "已批合计(元)", "年度余额(元)", "执行率", "预警等级"])
    grand_budget = 0
    grand_cats = [0] * len(categories)
    grand_spent = 0
    for d in depts:
        cat_vals = [matrix.get((d["id"], c), 0) for c in categories]
        spent = sum(cat_vals)
        left = d["budget"] - spent
        pct = (spent / d["budget"] * 100) if d["budget"] else 0.0
        level = "红线预警" if pct >= DANGER_PCT else "接近红线" if pct >= WARN_PCT else "运行正常"
        grand_budget += d["budget"]
        grand_spent += spent
        for idx, val in enumerate(cat_vals):
            grand_cats[idx] += val
        writer.writerow([
            csv_safe(d["name"]),
            f"{d['budget'] / 100:.2f}",
            *[f"{v / 100:.2f}" for v in cat_vals],
            f"{spent / 100:.2f}",
            f"{left / 100:.2f}",
            f"{pct:.1f}%",
            level,
        ])
    grand_pct = (grand_spent / grand_budget * 100) if grand_budget else 0.0
    grand_level = "红线预警" if grand_pct >= DANGER_PCT else "接近红线" if grand_pct >= WARN_PCT else "运行正常"
    writer.writerow([
        "全校合计",
        f"{grand_budget / 100:.2f}",
        *[f"{v / 100:.2f}" for v in grand_cats],
        f"{grand_spent / 100:.2f}",
        f"{(grand_budget - grand_spent) / 100:.2f}",
        f"{grand_pct:.1f}%",
        grand_level,
    ])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    response_cookie = None

    def log_message(self, *args):
        pass

    def _reply(self, status, value, mime="application/json", *, extra_headers=None):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.response_cookie:
            self.send_header("Set-Cookie", self.response_cookie)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _check_origin(self):
        port = self.server.server_port
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        if (len(hosts) != 1 or hosts[0] not in (f"127.0.0.1:{port}", f"localhost:{port}")
                or origins and origins != ["http://" + hosts[0]]
                or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
            raise RequestError(403, "仅允许本机同源访问。")

    def _token(self):
        tokens = []
        for header in self.headers.get_all("Cookie", []):
            for part in header.split(";"):
                key, _, value = part.strip().partition("=")
                if key == SESSION_COOKIE:
                    tokens.append(value)
        if len(tokens) == 1 and re.fullmatch(r"[0-9a-f]{64}", tokens[0]):
            return tokens[0]
        return None

    def _role(self, required=True):
        token = self._token()
        with SESSION_LOCK:
            sessions = getattr(self.server, "finance_sessions", {})
            role, expiry = sessions.get(token, (None, 0))
            if expiry <= monotonic():
                sessions.pop(token, None)
                role = None
        if required and not role:
            raise RequestError(401, "请先登录教学账号。")
        return role

    def _replace_session(self, role):
        previous = self._token()
        token = secrets.token_hex(32) if role else ""
        with SESSION_LOCK:
            if not hasattr(self.server, "finance_sessions"):
                self.server.finance_sessions = {}
            sessions = self.server.finance_sessions
            sessions.pop(previous, None)
            now = monotonic()
            for key, (_, expiry) in list(sessions.items()):
                if expiry <= now:
                    del sessions[key]
            if role:
                if len(sessions) >= 256:
                    del sessions[next(iter(sessions))]
                sessions[token] = (role, now + SESSION_TTL)
        self.response_cookie = (f"{SESSION_COOKIE}={token}; Path=/api/; HttpOnly; SameSite=Strict; "
                                f"Max-Age={SESSION_TTL if role else 0}")
        return self._reply(200, {"role": role})

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "请提交 JSON 数据。")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch("[0-9]{1,9}", lengths[0]) or "Transfer-Encoding" in self.headers:
            raise RequestError(400, "请求长度无效。")
        size = int(lengths[0])
        if size > 8192:
            raise RequestError(413, "申请内容过长。")
        try:
            data = json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, RecursionError):
            raise RequestError(400, "JSON 格式无效。") from None
        if not isinstance(data, dict):
            raise RequestError(400, "请提交 JSON 对象。")
        return data

    def _route(self):
        self.response_cookie = None
        self._check_origin()
        parsed = urlsplit(self.path)
        route = parsed.path
        if self.headers.get_all("X-Finance-Role", []):
            raise RequestError(403, "教学身份仅由登录会话确定。")
        if self.command in ("GET", "HEAD"):
            if route == "/api/session":
                return self._reply(200, {"role": self._role(required=False)})
            if route == "/api/dashboard":
                return self._reply(200, dashboard(self.server.database, self._role()))
            if route == "/api/export/claims.csv":
                payload = export_claims_csv(self.server.database, self._role(), parsed.query)
                return self._reply(
                    200, payload, "text/csv",
                    extra_headers={"Content-Disposition": 'attachment; filename="claims-export.csv"'},
                )
            if route == "/api/export/summary.csv":
                payload = export_summary_csv(self.server.database, self._role())
                return self._reply(
                    200, payload, "text/csv",
                    extra_headers={"Content-Disposition": 'attachment; filename="reconciliation-summary.csv"'},
                )
            name = "index.html" if route == "/" else route.removeprefix("/")
            if name in ASSETS:
                asset = FRONTEND / name
                if asset.is_file() and not asset.is_symlink():
                    return self._reply(200, asset.read_bytes(), ASSETS[name])
        elif self.command == "POST":
            if route == "/api/login":
                data = self._body()
                username, password = data.get("username"), data.get("password")
                if (set(data) != {"username", "password"} or not isinstance(username, str)
                        or not isinstance(password, str) or username not in DEMO_PASSWORDS
                        or password != DEMO_PASSWORDS[username]):
                    raise RequestError(401, "教学账号或密码不正确。")
                return self._replace_session(username)
            if route == "/api/logout":
                if self._body():
                    raise RequestError(400, "退出登录不接受其他字段。")
                return self._replace_session(None)
            if route == "/api/budgets/adjust":
                return self._reply(200, adjust_budget(self.server.database, self._role(), self._body()))
            if route == "/api/claims/batch-decision":
                return self._reply(200, batch_decide(self.server.database, self._role(), self._body()))
            m_withdraw = re.fullmatch(r"/api/claims/([1-9][0-9]{0,17})/withdraw", route)
            if m_withdraw:
                return self._reply(200, withdraw_claim(self.server.database, self._role(), int(m_withdraw[1]), self._body()))
            m_resubmit = re.fullmatch(r"/api/claims/([1-9][0-9]{0,17})/resubmit", route)
            if m_resubmit:
                return self._reply(200, resubmit_claim(self.server.database, self._role(), int(m_resubmit[1]), self._body()))
            m_final = re.fullmatch(r"/api/claims/([1-9][0-9]{0,17})/final-decision", route)
            if m_final:
                return self._reply(200, final_decide(self.server.database, self._role(), int(m_final[1]), self._body()))
            match = re.fullmatch(r"/api/claims/([1-9][0-9]{0,17})/decision", route)
            if route == "/api/claims" or match:
                result = change(self.server.database, self._role(), self._body(), int(match[1]) if match else None)
                return self._reply(200 if match else 201, result)
        else:
            raise RequestError(405, "不支持该请求方法。")
        raise RequestError(404, "找不到该资源。")

    def do_GET(self):
        try:
            self._route()
        except RequestError as exc:
            self._reply(exc.status, {"error": str(exc)})
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed: claims.invoice_no" in str(exc):
                self._reply(409, {"error": "该发票号码已被其他在途或已批报销单占用，不能重复报销。"})
            else:
                self._reply(503, {"error": "本机数据库暂时不可用，请刷新后核对结果。"})
        except sqlite3.Error:
            self._reply(503, {"error": "本机数据库暂时不可用，请刷新后核对结果。"})

    do_POST = do_HEAD = do_OPTIONS = do_PATCH = do_DELETE = do_PUT = do_GET


def main():
    parser = argparse.ArgumentParser(description="校园经费教学样板（虚构数据）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, help="默认保存在 ~/.heliu/campus-finance.sqlite3")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.database = (args.db or Path.home() / ".heliu" / "campus-finance.sqlite3").expanduser().resolve()
        initialize(server.database)
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
