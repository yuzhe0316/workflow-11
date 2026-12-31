"""Fetch public product documentation. Never send a prompt, account or project identifier."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
import re
from urllib.request import build_opener, HTTPRedirectHandler, Request

from .store import utcnow

# Keep reference targets, queries and suggested decisions under version control.
# Matching the body is mandatory. Neither page markup nor arbitrary text enters the prompt.
GUIDES = {
    "exchange": [
        ("listing", "https://woocommerce.com/document/managing-products/add-product/",
         ("product", "price"), "发布商品时核对名称、说明与标价，提交后核实新商品可查询", "R1"),
        ("restock", "https://woocommerce.com/document/managing-orders/order-statuses/",
         ("cancel", "stock"), "取消订单时恢复可售状态，已交付的订单不能沿用该操作", "R2"),
        ("inventory", "https://developer.ebay.com/api-docs/sell/inventory/overview.html",
         ("inventory", "offer"), "区分商品资料和可售库存，在提交订单时再次核对库存", "R2"),
        ("order_index", "https://woocommerce.com/document/managing-orders/",
         ("order", "status"), "按交易状态区分下一步操作，订单列表应限制访问范围", "R3"),
        ("validation", "https://www.w3.org/WAI/tutorials/forms/validation/",
         ("required", "input"), "价格和必填项需在服务端复验，拒绝后不产生交易数据", "R1"),
    ],
    "registry": [
        ("views", "https://support.airtable.com/articles/5189551686-getting-started-with-airtable-views",
         ("records", "filter"), "按使用目的筛选记录，保留来源字段与全量清单", "R1"),
        ("groups", "https://www.notion.com/help/views-filters-and-sorts",
         ("group", "filter"), "保留分类和状态两个维度，按明细复算各组数据", "R4"),
        ("rows", "https://www.notion.com/help/tables",
         ("column", "row"), "先固定一行代表的业务对象，再定义名称、字段与单位", "R1"),
        ("tables", "https://www.w3.org/WAI/tutorials/tables/",
         ("data tables", "headers"), "将字段名、单位和数据对应，确保分类汇总可回查原始记录", "R4"),
        ("validation", "https://www.w3.org/WAI/tutorials/forms/validation/",
         ("required", "input"), "明确必填项与可接受值，服务端独立拒绝无效写入", "R3"),
    ],
    "reservation": [
        ("hours", "https://learn.microsoft.com/en-us/microsoft-365/bookings/enter-business-information?view=o365-worldwide",
         ("business hours", "appointments"), "列出可预约时间范围，明确不接受的时段", "R1"),
        ("availability", "https://support.google.com/calendar/answer/11608416?hl=en",
         ("availability", "booking page"), "将可约时段与占用状态一起呈现，提交时重新核对", "R1"),
        ("booking", "https://support.microsoft.com/en-gb/office/customize-your-booking-page",
         ("booking page", "booking"), "明确告知可约规则和操作结果，保留取消入口", "R2"),
    ],
    "marketplace": [
        ("restock", "https://woocommerce.com/document/managing-orders/order-statuses/",
         ("cancel", "stock"), "取消后同步恢复可用库存，并验证不会重复恢复", "R3"),
        ("inventory", "https://developer.ebay.com/api-docs/sell/inventory/overview.html",
         ("offer", "inventory"), "区分可交易与已占用，服务端只接受一个买家，不模拟真实付款", "R2"),
        ("cancellation", "https://www.ebay.com/help/buying/buy-now/cancel-order?id=4004",
         ("purchase history", "cancel"), "在本人记录中呈现取消条件和处理结果", "R3"),
    ],
    "forms": [
        ("validation", "https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Forms/Form_validation",
         ("constraint validation", "required"), "在提交前检查输入范围，保留有效字段", "输入校验"),
        ("errors", "https://www.w3.org/WAI/tutorials/forms/notifications/",
         ("error", "notification"), "将错误关联到对应控件，提供明确的恢复路径", "错误恢复"),
    ],
    "finance": [
        ("approval", "https://finance.uw.edu/travel/reimbursementsystemapprovals",
         ("approval flow", "expense partner"), "教师申请与财务审批分开，保留操作角色", "R2"),
        ("records", "https://finance.uw.edu/travel/receipts",
         ("receipts", "proof of payment"), "保留申请与审批记录，明确未覆盖真实凭证查验", "R4"),
    ],
}

# A document index may point to one of these articles. Do not follow arbitrary
# hrefs, redirects, query strings or model-supplied URLs.
_RELATED = {
    "inventory": [
        ("recheck", "https://developer.ebay.com/api-docs/sell/static/inventory/realtime-inventory-check.html",
         ("quantity", "inventory", "checkout"), "同一件商品同时下单，在服务端核对仅一次成功", "R2"),
        ("offer", "https://developer.ebay.com/api-docs/sell/static/inventory/publishing-offers.html",
         ("publish", "offer", "required"), "明确商品发布必填项，验证错误输入不写入商品", "R1"),
    ],
    "order_index": [
        ("order_detail", "https://woocommerce.com/document/managing-orders/view-edit-or-add-an-order/",
         ("order", "status"), "将交接动作限制在对应订单状态和参与者范围内", "R3"),
        ("order_test", "https://woocommerce.com/document/managing-orders/testing-orders/",
         ("order", "test"), "用隔离数据重放交易并核对订单、商品和流水", "R4"),
    ],
}
_TECHNICAL = [
    ("transaction", "https://www.sqlite.org/lang_transaction.html",
     ("commit", "rollback"), "注入审计写入失败，确认业务记录一同回滚", "R4"),
]
_TOPICS = {
    "商品发布": (r"上架|发布商品|发布闲置|卖家发布|商品发布|标价|定价", ("listing", "offer")),
    "库存争用": (r"抢购|并发|超卖|库存|独占|重复下单", ("inventory", "recheck")),
    "交付收货": (r"确认收货|卖家交付|订单状态|交接", ("order_index", "order_detail")),
    "取消与恢复": (r"取消|撤销|释放|重购", ("restock", "cancellation")),
    "预约时段": (r"时段|预约|可用时间", ("hours", "availability", "booking")),
    "台账字段": (r"记录|字段|台账|登记|增删改查", ("views", "rows")),
    "分类汇总": (r"分类|统计|汇总|下钻", ("groups", "tables")),
    "审批分工": (r"报销|审批|预算", ("approval",)),
    "凭证核对": (r"票据|发票|报销|凭证", ("records",)),
    "持久化与回滚": (r"审计|事务|回滚|对账|重启", ("transaction", "order_test")),
    "输入与反馈": (r"输入|表单|校验|提示", ("validation", "errors")),
}
_PUBLISHERS = {
    "woocommerce.com":"WooCommerce", "developer.ebay.com":"eBay Developers", "www.ebay.com":"eBay",
    "www.notion.com":"Notion", "support.airtable.com":"Airtable", "www.sqlite.org":"SQLite",
    "support.google.com":"Google", "learn.microsoft.com":"Microsoft", "support.microsoft.com":"Microsoft",
    "finance.uw.edu":"华盛顿大学", "www.w3.org":"W3C", "developer.mozilla.org":"MDN",
}
_FOCUS = {key: topic for topic, (_, keys) in _TOPICS.items() for key in keys}

# No raw web content is relayed as instructions. A tag only means the
# corresponding terms occurred near one another in the fetched page.
_SIGNALS = {
    "商品数量": ("inventory", "quantity"), "发布条件": ("publish", "required"),
    "下单与库存": ("checkout", "stock"), "取消与库存": ("cancel", "stock"),
    "订单状态": ("order", "status"), "购买记录": ("purchase history", "cancel"),
    "价格字段": ("product", "price"), "预约可用时间": ("booking", "availability"),
    "营业时间": ("business hours", "appointments"), "分类与筛选": ("group", "filter"),
    "排序与筛选": ("sort", "filter"), "行列结构": ("column", "row"),
    "事务恢复": ("commit", "rollback"), "付款凭证": ("receipt", "proof of payment"),
    "审批角色": ("approval", "expense partner"), "必填输入": ("input", "required"),
    "错误反馈": ("error", "notification"),
}


def _observations(body):
    result = []
    for label, (first, second) in _SIGNALS.items():
        if second not in body:
            continue
        for match in re.finditer(re.escape(first), body):
            if second in body[max(0,match.start()-320):match.end()+320]:
                result.append(label)
                break
    return result


def plan_for(variant, proposal):
    """Only the local selector sees these fields. Request URLs never contain user text."""
    guides = list(GUIDES[variant])
    if variant != "forms" and proposal.get("kind") in ("split_web", "rest_api"):
        guides += _TECHNICAL
    signals = " ".join([*proposal.get("operations", []), *proposal.get("acceptance", [])])
    relevant = {_FOCUS[g[0]] for g in guides}
    mentions = {k: list(re.finditer(regex, signals)) for k, (regex, _) in _TOPICS.items() if k in relevant}
    focus = sorted((k for k, hits in mentions.items() if hits),
                   key=lambda k: (-len(mentions[k]), mentions[k][0].start()))
    # Cover business behavior first. Generic validation and implementation
    # notes can supplement, but cannot substitute for domain evidence.
    minimum = {"exchange":2, "marketplace":2, "registry":1, "reservation":1, "finance":2, "forms":0}[variant]
    plan = dict(version=1, focus=focus or list(dict.fromkeys(_FOCUS[g[0]] for g in guides[:2])),
                minimum=2, domain_minimum=minimum, channel=proposal.get("kind", ""))
    def rank(g):
        key = g[0]
        return (_kind(key) != "domain", _FOCUS[key] not in plan["focus"], key == "validation")
    return plan, sorted(guides, key=rank)


def _kind(key):
    return "support" if key in ("validation", "errors", "tables", "transaction") else "domain"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self.words, self.ignore, self.heading = [], [], 0, False
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a" and not self.ignore and len(self.links) < 1200:
            href = dict(attrs).get("href")
            if href and len(href) <= 400:
                self.links.add(href)
        if tag in ("script", "style", "template", "noscript"):
            self.ignore += 1
        if tag == "title":
            self.heading = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template", "noscript"):
            self.ignore = max(0, self.ignore - 1)
        if tag == "title":
            self.heading = False

    def handle_data(self, data):
        if not self.ignore:
            (self.title if self.heading else self.words).append(data)


def _fetch(url):
    request = Request(url, headers={"User-Agent": "Heliu/1.7 public product reference", "Accept": "text/html"})
    with build_opener(_NoRedirect()).open(request, timeout=9) as response:
        if response.status != 200 or response.geturl() != url or response.headers.get_content_type() != "text/html":
            raise ValueError
        body = response.read(1_048_577)
        if len(body) > 1_048_576:
            raise ValueError
        return body


def _read(guide):
    key, url, terms, pattern, requirement = guide
    try:
        raw = _fetch(url)
        page = _Body()
        page.feed(raw.decode("utf8", "replace"))
        page.close()
        body = " ".join(" ".join(page.words).casefold().split())
        title = " ".join(" ".join(page.title).split())[:120]
        if not title or not all(term in body for term in terms):
            return dict(id=key, url=url, error="网页缺少可核对的流程说明")
        children = []
        if key in _RELATED:
            for href in page.links:
                try:
                    resolved = urljoin(url, href).partition("#")[0]
                except ValueError:
                    continue
                children.extend(g[0] for g in _RELATED[key] if g[1] == resolved)
        return dict(id=key, url=url, title=title, terms=list(terms), proposal=pattern, requirement=requirement,
                    observations=_observations(body), sha256=sha256(raw).hexdigest(),
                    checked_at=utcnow(), related=sorted(set(children)))
    except (OSError, ValueError, RuntimeError, EOFError):
        return dict(id=key, url=url, error="公开资料暂时无法访问")


def collect(variant, previous=None, *, proposal=None):
    """Reuse a successful source in this run only, when the evidence and guide still match."""
    plan, guides = plan_for(variant, proposal or {})
    prior = previous or {}
    entries = prior.get("sources", []) if prior.get("variant") == variant and prior.get("plan") == plan else []
    now = datetime.now(timezone.utc)
    def resolve(guide):
        key, url, terms, proposal, requirement = guide
        for entry in entries:
            if (entry.get("id") != key or entry.get("url") != url or entry.get("terms") != list(terms)
                    or entry.get("proposal") != proposal or entry.get("requirement") != (
                        "" if plan["channel"] == "static_web" else requirement)
                    or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256","")))):
                continue
            try:
                age = now - datetime.fromisoformat(entry["checked_at"])
            except (KeyError, ValueError, TypeError):
                continue
            if timedelta(0) <= age <= timedelta(hours=24):
                return dict(entry, reused=True)
        return _read(guide)

    # At most four initial reads and two follow-ups. A retry reuses
    # only the successful records of this same run, never a public global cache.
    domain = [g for g in guides if _kind(g[0]) == "domain"]
    support = [g for g in guides if _kind(g[0]) == "support"]
    if plan["channel"] == "rest_api":
        support = [g for g in support if g[0] == "transaction"]
    initial = domain[:3] + support[:max(1, 3 - len(domain))]
    parents = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(resolve, initial))
        follow = []
        for row in results:
            if "sha256" not in row:
                continue
            choices = [g for g in _RELATED.get(row["id"], []) if g[0] in row.get("related", [])]
            if variant == "marketplace":
                choices = [g for g in choices if g[0] == "recheck"]
            if choices:
                priorities = {topic: i for i, topic in enumerate(plan["focus"])}
                chosen = min(choices, key=lambda g: priorities.get(_FOCUS[g[0]], len(priorities)))
                follow.append(chosen)
                parents[chosen[0]] = row["id"]
        remaining = [g for g in domain if g not in initial]
        if remaining and (not follow or sum("sha256" in r for r in results) < 3
                          or not any(r["id"] in ("restock", "order_index") and r.get("sha256") for r in results)
                          or _FOCUS[remaining[0][0]] in plan["focus"]):
            follow.append(remaining[0])
        results.extend(pool.map(resolve, follow[:2]))
    sources, unavailable, seen = [], [], set()
    for row in results:
        key = row["id"]
        row.update(focus=_FOCUS[key], kind=_kind(key), publisher=_PUBLISHERS[urlsplit(row["url"]).hostname])
        if plan["channel"] == "static_web":
            # A prototype generates its own requirement IDs after the meeting.
            row["requirement"] = ""
        if key in parents:
            row["discovered_from"] = parents[key]
        if "error" in row:
            unavailable.append(row)
        elif row["sha256"] in seen:
            unavailable.append(dict(id=key, url=row["url"], error="内容与已核验页面重复，不重复计数。"))
        else:
            sources.append(row)
            seen.add(row["sha256"])
    gaps = []
    count = sum(r["kind"] == "domain" for r in sources)
    if count < plan["domain_minimum"]:
        gaps.append(f"还缺 {plan['domain_minimum']-count} 份同类业务资料，通用技术资料不能替代。")
    if len(sources) < plan["minimum"] and not gaps:
        gaps.append(f"还缺 {plan['minimum']-len(sources)} 份内容不同的参考资料。")
    if variant == "exchange" and count >= 2:
        ids = {r["id"] for r in sources}
        if not ids.intersection({"restock", "order_index", "order_detail"}):
            gaps.append("缺少订单状态或取消恢复依据，商品资料不能覆盖交接流程。")
        if not ids.intersection({"listing", "inventory", "offer", "recheck"}):
            gaps.append("缺少商品发布或库存资料，不能只依靠订单说明设计商品市场。")
    return dict(variant=variant, plan=plan, sources=sources, unavailable=unavailable, gaps=gaps,
                sufficient=not gaps, method="核验公开指南及其白名单内的关联文章。同轮重试最多沿用 24 小时内已核对的页面。")


def briefing(report):
    # Only allow trusted local terms, proposals and IDs to cross into Agent instructions.
    return [dict(id=r["id"], terms=r["terms"], proposal=r["proposal"], requirement=r["requirement"],
                 observations=[tag for tag in r.get("observations", []) if tag in _SIGNALS],
                 publisher=r.get("publisher"), focus=r.get("focus"), kind=r.get("kind"))
            for r in report["sources"]]


class CoverageGapError(ValueError):
    """C02: Raised when WB02 expectation mapping leaves user statements uncovered."""

    def __init__(self, message: str, audit: dict):
        super().__init__(message)
        self.audit = audit


def validate_decisions(data, report, acceptance):
    """One decision per reference and one contract per user expectation, or pause."""
    from .whitebox import traceability_view

    selected = data.get("decisions")
    keys = {r["id"] for r in report["sources"]}
    if not isinstance(selected, dict) or set(selected) != keys:
        raise ValueError("缺少逐项调研取舍，暂不冻结方案。")
    notes, links = {}, []
    for source in report["sources"]:
        key = source["id"]
        choice = selected[key]
        disposition = "recorded"
        if isinstance(choice, dict):
            disposition = choice.get("action")
            if disposition not in ("adopt", "adapt", "reject"):
                raise ValueError(f"资料 {key} 缺少采纳、调整或舍弃的明确结论。")
            choice = choice.get("reason")
        elif report.get("plan", {}).get("channel") in ("split_web", "rest_api"):
            raise ValueError(f"资料 {key} 需要明确标注采纳、调整或舍弃，不能根据自由文本推断。")
        if not isinstance(choice, str) or not 4 <= len(choice.strip()) <= 300:
            raise ValueError(f"资料 {key} 缺少可复核的取舍理由。")
        notes[key] = choice.strip()
        links.append(dict(source_id=key, requirement=source["requirement"], decision=notes[key],
                          disposition=disposition, sha256=source["sha256"]))
    trace = data.get("mapping")
    if not isinstance(trace, list) or len(trace) != len(acceptance):
        count = len(trace) if isinstance(trace, list) else 0
        audit = traceability_view.analyze_requirement_coverage(
            {"architecture": {"acceptance": acceptance}, "stage": "meeting"},
            acceptance_override=acceptance,
            mapping_override=trace if isinstance(trace, list) else [],
        )
        raise CoverageGapError(
            f"用户预期存在未覆盖项。需要按原顺序关联 {len(acceptance)} 项，产品席返回 {count} 项。",
            audit=audit,
        )
    gaps = [f"第{i}项「{str(item)[:55]}」" for i, (item, row) in enumerate(zip(acceptance, trace), 1)
            if not isinstance(row, list) or not row or
            not all(isinstance(key, str) and re.fullmatch("R[1-4]", key) for key in row)]
    if gaps:
        sanitized_trace = [
            row if (isinstance(row, list) and all(isinstance(k, str) and re.fullmatch("R[1-4]", k) for k in row)) else []
            for row in trace
        ]
        audit = traceability_view.analyze_requirement_coverage(
            {"architecture": {"acceptance": acceptance}, "stage": "meeting"},
            acceptance_override=acceptance,
            mapping_override=sanitized_trace,
        )
        details = [
            f"第{u['index']}项「{u['statement'][:55]}」（{u['category_label']}）"
            for u in audit.get("uncovered", [])[:4]
        ]
        raise CoverageGapError(
            "用户预期存在未覆盖项。" + "、".join(details or gaps[:4]) +
            f"（共 {len(gaps)} 项）。需补齐实际验收依据并关联 R1–R4。",
            audit=audit,
        )
    return dict(decisions=notes, reference_links=links, mapping=[dict(expectation=t, contracts=sorted(set(refs)))
                                             for t, refs in zip(acceptance, trace)])


def bind_tasks(tasks, links):
    """A rejected idea stays visible in the rationale, never as an instruction to a worker."""
    for task in tasks:
        task["reference_ids"] = [link["source_id"] for link in links if link["disposition"] != "reject"
                                 and link["requirement"] in task["requirement_ids"]]


def check_links(state):
    """Reconcile source, decision, contract and task before spending more requests."""
    report = state.get("research") or {}
    if not report.get("plan"):
        return
    spec = state["spec"]
    links = spec.get("reference_links")
    meeting = state["meeting"]
    if (not links or links != meeting.get("reference_links") or spec["decisions"] != meeting["decisions"]
            or len(links) != len(report["sources"]) or not report["sufficient"]):
        raise ValueError("调研取舍与冻结规格不一致，请先核对方案。")
    ids = {r["id"] for r in spec["requirements"]}
    for link, source in zip(links, report["sources"]):
        if (link["source_id"] != source["id"] or link["sha256"] != source["sha256"]
                or link["decision"] != spec["decisions"].get(source["id"])
                or link["requirement"] != source["requirement"] or link["requirement"] not in ids):
            raise ValueError("调研来源未关联到对应验收条款。")
    for task in state.get("work_plan", []):
        expected = dict(task)
        bind_tasks([expected], links)
        if task.get("reference_ids") != expected["reference_ids"]:
            raise ValueError("编排任务缺少对应的调研取舍或引入了已舍弃方案。")
