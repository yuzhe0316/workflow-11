"""Attach the same category reconciliation contract to inventory or time-slot services."""
from .adaptive_profile import _once

ASSERTION = "统计 · 分类占用与明细对账"

SERVER = '''        usage = {}
        for item in resources:
            group = item["category"]
            row = usage.setdefault(group, dict(category=group, total=0, used=0))
            row["total"] += len(item["slots"])
            row["used"] += sum(not slot["available"] for slot in item["slots"])
        return dict(utilization=list(usage.values()), domain=CONFIG["domain"],'''

CHECK = '''    def test_utilization(self):
        initial = self.dashboard()
        amounts = {}
        for item in initial["resources"]:
            amounts[item["category"]] = amounts.get(item["category"],0) + len(item["slots"])
        expected = [dict(category=k, total=v, used=0) for k,v in amounts.items()]
        self.assertEqual(initial["utilization"], expected)
        booking = self.post(201)
        expected[0]["used"] = 1
        other = self.dashboard("bob")
        self.assertEqual(other["utilization"], expected)
        self.assertEqual(other["bookings"], [])
        self.post(200, data={}, cancel=booking["id"])
        expected[0]["used"] = 0
        self.assertEqual(self.dashboard()["utilization"], expected)

'''

PANEL = '''<section id="util" aria-labelledby="util-label">
        <div><h2 id="util-label">分类占用</h2><span id="util-period"></span></div>
        <div id="util-groups"></div>
      </section>
      <div class="workspace">'''

CLIENT = '''  $('util-period').textContent = (data.timed ? '未来 7 天 · 全部时段' : '全部物品') +
    '　选择分类可查看清单，再次选择可取消筛选';
  $('util-groups').innerHTML = data.utilization.map(r =>
    '<button type="button" data-group="' + html(r.category) + '" aria-pressed="' + (r.category === group) + '">' +
    '<b>' + html(r.category) + '</b><span>' + r.used + ' / ' + r.total + ' · ' +
    (100*r.used/r.total).toFixed(1) + '%</span><progress value="' + r.used + '" max="' + r.total +
    '" aria-label="' + html(r.category) + '占用"></progress></button>').join('');
  $('util-groups').onclick = event => {
    const button = event.target.closest('button[data-group]');
    if (!button) return;
    group = group === button.dataset.group ? '' : button.dataset.group;
    choice = null;
    $('search').value = '';
    paint();
  };
  const groups = ['',...new Set(data.resources.map(r => r.category))];'''

STYLE = """
#util{margin:0 0 22px;padding-block:15px;border-block:1px solid var(--line)}
#util>div:first-child{display:flex;align-items:baseline;gap:15px}
#util-label{font-size:15px;margin:0}
#util-period{font-size:12px;color:var(--muted)}
#util-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px 16px;margin-top:10px}
#util-groups button{display:grid;text-align:left;grid-template-columns:1fr auto;gap:6px 10px;border-radius:7px;padding:8px;font-size:13px}
#util-groups button:is(:hover,[aria-pressed=true]){background:var(--wash);color:var(--accent)}
#util-groups progress{width:100%;grid-column:1/-1;height:9px;accent-color:var(--accent)}
#util-groups span{font-variant-numeric:tabular-nums}
"""


def extend(profile):
    """An optional feature changes the product, the work breakdown and both independent gates."""
    render = profile.render

    def with_usage(brand, theme):
        files = render(brand, theme)
        files["backend/server.py"] = _once(files["backend/server.py"],
            r'^        return dict\(domain=CONFIG\["domain"\],', SERVER)
        files["backend/checks.py"] = _once(files["backend/checks.py"],
            r'^    def test_catalog\(self\):', CHECK + '    def test_catalog(self):')
        if not profile.api_only:
            files["frontend/index.html"] = _once(files["frontend/index.html"], '<div class="workspace">', PANEL)
            files["frontend/app.js"] = _once(files["frontend/app.js"], r"^  const groups = .*", CLIENT)
            files["frontend/style.css"] += STYLE
        return files

    profile.render = with_usage
    profile.utilization = True
    units = "未来七天所有可选时段" if profile.domain=="reservation" else "清单中的物品"
    profile.REQUIREMENTS[0] = (profile.REQUIREMENTS[0][0]+"与分类占用",
        profile.REQUIREMENTS[0][1]+f"按分类汇总{units}的总数和占用数，提交与取消后与明细一致。")
    profile.TESTS[0][0].append("test_utilization")
    if not profile.api_only:
        profile.TESTS[0][1].extend([ASSERTION,"统计 · 取消后占用归零"])
    profile.SCOPE += " · 分类占用统计"
    profile.CONTROLS.append("聚合只返回分类与计数，不暴露个人记录")
    profile.API = [*profile.API, "GET /api/dashboard 返回 utilization 分类汇总"]
    profile.GUIDE += f"""
## 分类占用统计

统计范围为{units}。GET /api/dashboard 的 utilization 按分类返回 category、total 和 used。
提交、取消后重新读取，聚合数应与 resources 中的状态逐项相符。统计包含所有身份的占用，不包含其他人的预订详情。
"""
    revised = []
    for key,title,role,path,deps,refs in profile.BLUEPRINT:
        if key == "T3":
            revised.append(("U1","分类汇总与明细对账","统计","backend/server.py",["T2"],[1]))
            deps = [*deps, "U1"]
        if key == "T4":
            title += "与分类下钻"
            deps = [*deps,"U1"]
        revised.append((key,title,role,path,deps,refs))
    profile.BLUEPRINT = revised
    return profile

