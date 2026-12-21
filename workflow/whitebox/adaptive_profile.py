"""Bind simulated catalog data to the two existing resource contracts."""
from copy import deepcopy
import json
import re

from . import resource


# Plain text only. These values appear in source literals, HTML, Markdown and
# the frozen acceptance criteria. Never accept code, URLs or contact details.
_TEXT = re.compile(r"[\u3400-\u9fffA-Za-z0-9 ·、。，,：:（）()¥￥.%％+×°㎡²–—/-]+")
_PRIVATE = re.compile(
    r"(?:[0-9][ ()-]*){7}|电话|手机号码?|身份证|联系人|微信|住址|密码|密钥|"
    r"\b(?:token|password|api[ -]?key|secret|sk-[a-z0-9]{8,})\b", re.I)


def _text(value, field, limit):
    if type(value) is not str or not 1 <= len(value) <= limit or not _TEXT.fullmatch(value):
        raise ValueError(f"{field}仅接受 1 至 {limit} 字的单行纯文本。")
    value = " ".join(value.split())
    if (not re.search(r"[\u3400-\u9fffA-Za-z0-9]", value) or _PRIVATE.search(value)
            or re.search(r"//|\.\.|www\.|[a-z]+\s*[:：]", value, re.I)):
        raise ValueError(f"{field}请使用不含网址、联系方式和敏感信息的模拟数据。")
    return value


def normalize(domain, raw):
    """Copy only the display fields. Identity, endpoints and slot rules stay local."""
    if domain not in ("reservation", "marketplace"):
        raise ValueError("清单仅适用于分时预约或单件独占预订。")
    if type(raw) is not dict or set(raw) != {"title", "unit", "items"}:
        raise ValueError("清单须且仅可包含 title、unit 和 items。")
    title = _text(raw["title"], "清单标题", 32)
    unit = _text(raw["unit"], "资源称谓", 10)
    if (domain == "marketplace" and re.search("按时段|分时预约|时段预约", title) or
            domain == "reservation" and re.search("独占下单|商品抢购|唯一库存", title)):
        raise ValueError("清单标题与冻结的资源占用方式不符。")
    if type(raw["items"]) is not list or not 2 <= len(raw["items"]) <= 16:
        raise ValueError("清单需要 2 至 16 个模拟条目。")
    items, names = [], set()
    for row in raw["items"]:
        if type(row) is not list or len(row) != 3:
            raise ValueError("每个条目须为名称、分类、描述组成的数组。")
        name = _text(row[0], "名称", 32)
        category = _text(row[1], "分类", 16)
        detail = _text(row[2], "描述", 100)
        if name.casefold() in names or category == "全部":
            raise ValueError("条目名称不得重复，分类不能使用“全部”。")
        names.add(name.casefold())
        items.append([name, category, detail])
    return dict(title=title, unit=unit, items=items)


def _once(source, pattern, replacement):
    """Fail closed on template drift. Never interpret data as a regex replacement."""
    result, count = re.subn(pattern, lambda _: replacement, source, flags=re.M)
    if count != 1:
        raise ValueError("资源组件的装配位置已变化，请核对本地模板。")
    return result


def _backend(sources, catalog, timed):
    # Reuse the reviewed server's configuration, including its fingerprinting,
    # roles and time window. Only replace the original catalog literal.
    original = resource.ROOMS if timed else resource.ITEMS
    server = _once(sources["backend/server.py"], re.escape(f"'resources': {original!r}"),
                   f"'title': {catalog['title']!r}, 'unit': {catalog['unit']!r}, 'resources': {catalog['items']!r}")
    sources["backend/server.py"] = _once(
        server, 'timed=CONFIG\\["timed"\\], resources=resources',
        'timed=CONFIG["timed"], title=CONFIG["title"], unit=CONFIG["unit"], resources=resources')

    # Freeze expected values in the existing HTTP test, independent of the
    # server configuration and database contents. Keep the original test IDs.
    assertion = '        self.assertEqual(data["domain"], DOMAIN)'
    sources["backend/checks.py"] = _once(
        sources["backend/checks.py"], re.escape(assertion), assertion + f"""
        expected = {catalog!r}
        self.assertEqual(data["timed"], {timed!r})
        self.assertEqual(data["title"], expected["title"])
        self.assertEqual(data["unit"], expected["unit"])
        self.assertEqual([[r["name"], r["category"], r["detail"]] for r in data["resources"]],
                         expected["items"])""")


def _frontend(sources, catalog, timed):
    title, unit = catalog["title"], catalog["unit"]
    terms = dict(title=title, unit=unit, context=unit + ("分时预约" if timed else "独占预订"),
                 search="搜索名称、分类或描述", counter=" 项　/　明日起 7 天" if timed else " 项　/　每项仅限一笔有效预订",
                 empty="选择空闲时段" if timed else "选择要预订的" + unit,
                 hint="每个时段为 1 小时，预约当天不可取消。" if timed else "确认后保留至本人取消，无需付款。",
                 submit="确认预约" if timed else "确认预订", records="我的预约" if timed else "我的预订",
                 active="可预订", taken="已预订", detail="同一编号只能有一笔有效预订")
    client = _once(sources["frontend/app.js"], r"^const terms = .*",
                   "const terms = " + json.dumps(terms, ensure_ascii=False) + ";")
    client = _once(client, r"^const artwork = \[[\s\S]*?\];\n", "")
    client = _once(client, r"""'<span class="art"><svg .*\n.*?</svg></span><span class="status">'""",
                   """'<span class="art">' + html(r.category) + ' · ' + String(r.id).padStart(2,'0') +
      '</span><span class="status">'""")
    # Exact full-name queries must remain unambiguous even when labels overlap.
    client = _once(client, r"^  const rows = data\.resources\.filter.*\n.*?includes\(q\)\);",
                   """  const candidates = data.resources.filter(r => !group || r.category === group);
  const exact = candidates.find(r => r.name.toLowerCase() === q);
  const rows = exact ? [exact] : candidates.filter(r =>
    [r.name,r.category,r.detail].join(' ').toLowerCase().includes(q));""")
    sources["frontend/app.js"] = _once(
        client, r"^    data = await http\(user, '/api/dashboard'\);",
        """    data = await http(user, '/api/dashboard');
    if (data.title !== terms.title || data.unit !== terms.unit) throw Error('清单配置不一致');""")
    sources["frontend/index.html"] = _once(sources["frontend/index.html"], "<title>", f"<title>{title} · ")
    sources["frontend/style.css"] += """
#categories{flex-wrap:wrap;min-width:0}
.find,.refresh{flex-shrink:0}
#board{overflow-wrap:anywhere}
.room{padding-block:10px}
.item .art{display:block;height:auto;min-height:46px;padding:13px 78px 13px 15px;font-size:13px}
.item strong{display:block}
"""


def profile(domain, api_only, catalog):
    """Adapt a fresh profile without changing the defaults used by legacy runs."""
    data = normalize(domain, catalog)
    result = resource.profile(domain, api_only)
    base_render = result.render
    timed = domain == "reservation"
    title, unit, items = data["title"], data["unit"], data["items"]
    action = "预约" if timed else "预订"
    listing = unit + ("与时段" if timed else "清单")
    rule = unit + ("时段冲突" if timed else "独占规则")
    exclusive = (f"同一{unit}的同一时段只能有一笔有效预约，其他时段仍可预约。" if timed else
                 f"每个{unit}编号只接受唯一选项 only，同一编号只能有一笔有效预订。")

    def render(brand, theme):
        sources = base_render(brand, theme)
        _backend(sources, data, timed)
        if not api_only:
            _frontend(sources, data, timed)
        return sources

    result.render = render
    result.catalog = deepcopy(data)
    result.BRAND = action + "台"
    result.SCOPE = f"{title} · {unit}" + ("分时预约" if timed else "独占预订") + " · " + result.SCOPE.partition(" · ")[2]
    result.TITLES[0] = title + "的交付范围"
    result.TITLES[4] = rule + "检查"
    result.FLOW = f"查询{listing} → 确认{action} → 本人查看与取消 → 释放占用"
    result.CONTROLS[0] = rule
    names = "、".join(row[0] for row in items)
    result.REQUIREMENTS[0] = (listing, f"《{title}》按顺序返回 {len(items)} 项{unit}（{names}），"
                             "逐项核对名称、分类和描述。" + result.REQUIREMENTS[0][1])
    result.REQUIREMENTS[1] = (action + "与并发", exclusive + "并发写入只有一次成功。")
    labels = {"T1": listing + "查询", "T2": rule + "与取消", "T4": listing + "与个人" + action}
    result.BLUEPRINT = [(key, labels.get(key, label), *rest) for key, label, *rest in result.BLUEPRINT]

    guide = _once(result.GUIDE, r"^# .*", "# " + title)
    guide = _once(guide, r"^3\. .*", "3. 成功返回 201 与记录 id，重复提交返回 409。" + exclusive)
    rows = "\n".join(f"| {i} | {name} | {category} | {detail} |"
                     for i, (name, category, detail) in enumerate(items, 1))
    result.GUIDE = guide + f"""
## 模拟{unit}清单

GET /api/dashboard 的 title 和 unit 分别为“{title}”和“{unit}”。resources 按下表顺序返回。

| 编号 | {unit}名称 | 分类 | 描述 |
| --- | --- | --- | --- |
{rows}

用 alice 确认“{items[0][0]}”的首个可用选项后，bob 不能重复{action}同一选项，仍可选择“{items[1][0]}”。
alice 取消后，bob 可以重新选择已释放的选项。{"预约只能在使用日期之前取消。" if timed else ""}
"""
    return result
