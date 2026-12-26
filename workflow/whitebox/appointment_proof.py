"""Additional evidence for new scheduled, browser-based deliveries only."""
import re
import json
import sqlite3
from hashlib import sha256
from contextlib import closing
from http.client import HTTPConnection
from urllib.parse import urlsplit
from .adaptive_profile import _once


def snapshot(url, root, observation):
    """Compare the live loopback service with its disposable SQLite database."""
    with closing(sqlite3.connect((root/"ephemeral.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute("SELECT * FROM bookings ORDER BY id DESC")]
        audit = [dict(r) for r in db.execute(
            "SELECT a.id,a.actor,a.action,a.created,a.booking_id,b.resource_id,b.slot "
            "FROM audit a JOIN bookings b ON a.booking_id=b.id ORDER BY a.id")]
    target = observation["parallel"]["target"]
    matching = [r for r in rows if r["status"]=="active" and
                all(r[k]==target[k] for k in ("resource_id","slot"))]
    winner = [r["user"] for r in observation["parallel"]["responses"] if r["status"]==201]
    if (len(matching)!=1 or winner!=[matching[0]["owner"]] or len(rows)!=4 or len(audit)!=5 or
            [r["action"] for r in audit]!=["book","cancel","book","book","book"]):
        raise ValueError("并发预约与数据库或审计数量不一致。")
    for row in rows:
        actions = [r for r in audit if r["booking_id"]==row["id"]]
        if (not actions or any(not a["created"] or a["actor"]!=row["owner"] for a in actions)
                or len(actions)!=(1 if row["status"]=="active" else 2)):
            raise ValueError("预约与审计明细不一致。")
    totals = {}
    for user in ("alice","bob"):
        with closing(HTTPConnection("127.0.0.1", urlsplit(url).port, timeout=8)) as client:
            client.request("GET","/api/dashboard",headers={"X-User":user})
            response = client.getresponse()
            data = json.loads(response.read())
        occupied = {(r["resource_id"],r["slot"]) for r in rows if r["status"]=="active"}
        actual = {(r["id"],s["id"]) for r in data["resources"] for s in r["slots"] if not s["available"]}
        if (response.status!=200 or data["user"]!=user or actual!=occupied
                or data["bookings"]!=[r for r in rows if r["owner"]==user]):
            raise ValueError("身份视图与 SQLite 记录不一致。")
        totals[user] = data.get("utilization", [])
    return dict(bookings=rows, audit=audit, utilization=totals)


def capture(report, engine=None, state=None):
    from .browser_runner import record_images
    expected = {"confirmation":"选择与核对", "before-conflict":"冲突前", "after-conflict":"冲突后"}
    record_images(report, expected, engine, state)


def plan(proposal):
    if proposal.get("domain") != "reservation" or proposal.get("kind") != "split_web":
        return {}
    return {
        "R1": "核对目录全部名称、分类、位置描述，逐分类筛选与恢复、明日起连续七日及每日八个整点。"
              "前端设计规约和界面参考归入本项，WB03 冻结，WB08 实测。"
              + ("冬日版验证顶部身份栏、雪景插画、暖白底、松绿横幅、莓红主操作与七日时段表。"
                 if proposal.get("season")=="winter" else ""),
        "R2": "先选空闲时段，再在独立确认区核对后提交。切换日期放弃选择，确认前不写入。双身份同时抢占仅一次成功。",
        "R3": "个人记录隔离。预约开始前取消释放、拒绝重复取消，另一身份可再次选择原时段并确认。",
        "R4": "核对预约、取消、重新预约的操作人、动作、时间和关联的资源及时段。重启后比对双方完整看板及审计。"
              "WB10 在独立目录解压并重跑接口、浏览器与数据库检查，含取消后重新预约。"
    }


def extend(files):
    files["backend/checks.py"] = _once(files["backend/checks.py"], r"^    def test_restart\(self\):", CHECK)


CONFIRMATION = ("独立展示当前身份、分类、单元名称、位置描述、完整日期和时间，可放弃且不写入。"
                "并发后核对有效占用只增加一次，冲突方收到 409 后刷新时段与统计。")


def confirmation(files):
    """Reusable resource details and stale-client recovery, selected at spec freeze."""
    ui = files["frontend/app.js"]
    ui = _once(ui, "^  busy = true;$", """  busy = true;
  try {
    sessionStorage.setItem(identityKey, user);
  } catch {
    $('board').hidden = true;
    $('error').textContent = '浏览器会话存储不可用，已停止读取预约。';
    $('error').hidden = false;
    busy = false;
    return;
  }""")
    ui = _once(ui, re.escape("update('alice');"), """const identityKey = 'appointment:' + location.pathname.replace(/index[.]html$/, '');
try {
  const saved = sessionStorage.getItem(identityKey);
  if (saved !== null && !['alice','bob'].includes(saved)) throw Error();
  update(saved || 'alice');
} catch {
  $('error').textContent = '请在新的浏览器会话中选择模拟身份。';
  $('error').hidden = false;
}""")
    ui = _once(ui, r"^    \? '<strong>' \+ html\(current.name\).*\n      \(data.timed .*$",
               """    ? '<strong>' + html(current.name) + '</strong><dl class="review-fields">' +
      [['身份', data.users[data.user]], ['分类', current.category], ['位置', current.detail],
       ['日期', dayOf(choice.slot)], ['时段', timeText(choice.slot).split(' · ').pop()]]
        .map(([k,v])=>'<div><dt>'+k+'</dt><dd>'+html(v)+'</dd></div>').join('') + '</dl>'""")
    ui = _once(ui, re.escape("  $('submit').textContent = terms.submit;"),
               """  $('discard').hidden = !choice;
  $('submit').textContent = terms.submit;""")
    ui = _once(ui, re.escape("$('search').oninput"), """$('discard').onclick = () => {
  choice = null;
  paintList();
  $('notice').textContent = '已放弃选择，未提交。';
};
$('search').oninput""")
    ui = _once(ui, r"^  for \(const tile of .*aria-pressed.*$", "  paintList();")
    ui = _once(ui, r"^      const selected = .*", """      const selected = choice?.resource_id === r.id && choice.slot === s.id;
      const mine = data.bookings.some(b=>b.resource_id===r.id && b.slot===s.id && b.status==='active');
      const status = s.available ? (selected ? '已选' : '空闲') : (mine ? '本人' : '占用');
      label += '<small>'+status+'</small>';""")
    files["frontend/app.js"] = ui
    files["frontend/index.html"] = _once(files["frontend/index.html"], '<div id="selection"></div>',
        '<button type="button" id="discard" hidden>放弃选择</button><div id="selection"></div>')
    files["frontend/style.css"] += """
.review-fields{display:grid;gap:5px;margin-block:10px;font-size:13px}
.review-fields div{display:grid;grid-template-columns:3em minmax(0,1fr)}
.review-fields dt{color:var(--muted)}
.review-fields dd{margin:0;text-align:right;overflow-wrap:anywhere}
#discard{float:right;padding:3px 5px;text-decoration:underline;text-underline-offset:3px;font-size:12px}
.room .slot{height:48px;line-height:1.25}
.room .slot small{color:inherit;margin-top:2px;font-size:11px;line-height:1.15}
.room .slot:disabled{text-decoration:none;color:#525e58}
"""
    files["backend/checks.py"] = _once(files["backend/checks.py"],
        r'^    def test_parallel\(self\):', '''    def test_parallel_totals(self):
        before = self.dashboard()
        self.test_parallel()
        after = self.dashboard()
        self.assertEqual(sum(not s["available"] for r in after["resources"] for s in r["slots"]), 1)
        if "utilization" in before:
            expected = before["utilization"]
            expected[0]["used"] += 1
            self.assertEqual(after["utilization"], expected)
            self.assertEqual(self.dashboard("bob")["utilization"], expected)

    def test_parallel(self):''')


def precise(state):
    return (state.get("spec") or {}).get("slot_deadline") == "start" or (
        (state.get("frontend_revision") or {}).get("policy") == "slot_start")


def preserves_suite(state, old_hash, new_hash):
    """Re-derive both byte streams, independent of the job's proposed digests.

    Only the built-in two extra methods can be added. Neither a job-supplied
    patch nor a changed original assertion can satisfy both hashes.
    """
    revision = state.get("frontend_revision") or {}
    proof = (state.get("spec") or {}).get("appointment_proof")
    if (revision.get("policy") != "slot_start" or not proof
            or proof != plan(state.get("architecture") or {}) or state.get("variant") != "resource"):
        return False
    from .split import sources
    key = "backend/checks.py"
    original = sources(dict(state, frontend_revision=None))[key]
    extended = sources(state)[key]
    return (extended.count(EXTRA) == 1 and extended.replace(EXTRA, "", 1) == original
            and sha256(original.encode()).hexdigest() == old_hash == revision["before"].get(key)
            and sha256(extended.encode()).hexdigest() == new_hash == revision["after"].get(key))


def slot_start(files):
    """Versioned reservation module. Existing sign-offs keep their original renderer."""
    server = files["backend/server.py"]
    server = _once(server, "^from datetime import date, timedelta$", "from datetime import date, datetime, timedelta")
    server = _once(server, re.escape('row["slot"].split("T")[0] <= date.today().isoformat()'),
                   'datetime.fromisoformat(row["slot"]) <= datetime.now()')
    files["backend/server.py"] = server
    ui = files["frontend/app.js"]
    ui = _once(ui, r"^const today = \(\) => \{[\s\S]*?^\};",
               "const started = slot => new Date(slot).getTime() <= Date.now();")
    ui = _once(ui, re.escape("dayOf(b.slot) > today()"), "!started(b.slot)")
    ui = _once(ui, re.escape("dayOf(b.slot) <= today()"), "started(b.slot)")
    ui = _once(ui, "^  busy = true;$", """  busy = true;
  $('user').disabled = true;
  if (data && user !== data.user) $('board').hidden = true;""")
    files["frontend/app.js"] = ui.replace("预约当天不可取消。", "时段开始前可取消。")
    # Insert independent cases. Preserve every byte of the original tests.
    files["backend/checks.py"] = _once(files["backend/checks.py"], "^    def test_cancel", EXTRA + "    def test_cancel")


EXTRA = '''    def test_slot_cutoff(self):
        from datetime import datetime
        from runpy import run_path
        from unittest.mock import patch
        apply = run_path(str(SERVER))["apply_change"]
        invalid = apply.__globals__["Invalid"]
        for hour, minute, accepted in [(9, 0, True), (16, 59, True), (17, 0, False), (17, 1, False)]:
            with self.subTest(hour=hour, minute=minute):
                path = Path(self.tmp.name) / f"clock-{hour}-{minute}.sqlite3"
                apply.__globals__["initialize"](path)
                slot = self.body["slot"].split("T")[0] + "T17:00"
                key = apply(path, "alice", dict(self.body, slot=slot), None)["id"]
                now = datetime.fromisoformat(slot).replace(hour=hour, minute=minute)
                class Clock(datetime):
                    @classmethod
                    def now(cls):
                        return now
                with patch.dict(apply.__globals__, datetime=Clock):
                    if accepted:
                        self.assertEqual(apply(path, "alice", {}, key)["status"], "cancelled")
                    else:
                        with self.assertRaises(invalid) as error:
                            apply(path, "alice", {}, key)
                        self.assertEqual(error.exception.code, 409)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT status FROM bookings").fetchone()[0],
                                     "cancelled" if accepted else "active")
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 2 if accepted else 1)

    def test_rebook_stale_cancel(self):
        key = self.post(201)["id"]
        self.post(200, {}, cancel=key)
        other = self.post(201, user="bob")
        self.post(409, {}, cancel=key)
        self.assertEqual(self.dashboard("bob")["bookings"], [other])
        self.assertFalse(self.dashboard()["resources"][0]["slots"][0]["available"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 3)

'''


CHECK = '''    def test_schedule_and_audit(self):
        from datetime import date, datetime, timedelta
        path = Path(self.tmp.name) / "audit.sqlite3"
        def audit():
            with closing(sqlite3.connect(path)) as db:
                return db.execute("SELECT a.actor,a.action,b.resource_id,b.slot,a.created "
                                  "FROM audit a JOIN bookings b ON b.id=a.booking_id ORDER BY a.id").fetchall()
        def views(port):
            return [request(port, user=user)[1] for user in ("alice", "bob")]
        with running(path) as port:
            today = date.today()
            slots = [f"{today+timedelta(days=d)}T{h:02}:00" for d in range(1,8)
                     for h in (9,10,11,13,14,15,16,17)]
            for item in request(port)[1]["resources"]:
                self.assertEqual([s["id"] for s in item["slots"]], slots)
            code, row = request(port, "/api/bookings", self.body)
            self.assertEqual(code, 201)
            self.assertEqual(request(port, f"/api/bookings/{row['id']}/cancel", {})[0], 200)
            self.assertEqual(request(port, "/api/bookings", self.body, "bob")[0], 201)
            before = views(port)
            events = audit()
            self.assertEqual([e[:4] for e in events], [
                (actor, action, self.body["resource_id"], self.body["slot"])
                for actor, action in [("alice","book"), ("alice","cancel"), ("bob","book")]])
            for event in events:
                datetime.fromisoformat(event[4])
        with running(path) as port:
            self.assertEqual(views(port), before)
            self.assertEqual(audit(), events)

    def test_restart(self):'''
