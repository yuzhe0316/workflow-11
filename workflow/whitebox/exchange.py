"""Local single-item exchange. Freeze the actual catalog before scheduling."""
from types import SimpleNamespace
import re

from .adaptive_profile import _once, _text
from .resource import ROOT, PALETTE


def receipt(engine, state, api_only):
    """Correlate local CLI dispatches with role results, not provider attestation."""
    from .component_update import coding_roles
    update = state.get("component_update")
    if update and update.get("status") not in ("fresh", "assembled"):
        raise ValueError("本版组件尚未完成装配，不能签收。")
    expected = dict(meeting=("product", "architect", "challenger"),
                    planning=("pm", "scheduler", "estimator"),
                    design_review=("test_lead", "risk_manager", "reviewer"),
                    coding=tuple(role for role, _ in coding_roles(api_only, update)),
                    review=("product", "technology", "security"))
    runs = {(a["node"], a["role"]): a for a in state["agent_runs"]}
    with engine.store._connection() as db:
        rows = db.execute("""SELECT node_id,role,agent_id,channel,state FROM model_requests
                           WHERE run_id=? ORDER BY started_at,id""", (state["id"],)).fetchall()
    evidence = {(node, role, aid) for node, role, aid, channel, status in rows
                if channel == "cli" and status == "succeeded"}
    records = []
    for stage, roles in expected.items():
        for role in roles:
            item = runs.get((stage, role))
            if (not item or item["status"] != "completed" or item.get("model") != state["model"]
                    or (stage, role, item["id"]) not in evidence
                    or (stage == "review" and item["output"].get("verdict") != "pass")):
                raise ValueError(f"缺少本次本地 CLI 的有效回执 · {stage} / {role}")
            records.append(dict(stage=stage, role=role, agent=item["id"], model=item["model"]))
    return dict(run=state["id"], service="@codex", model=state["model"], reasoning=state.get("reasoning"),
                domain="finance" if state["variant"]=="finance" else "exchange",
                templates=(state.get("architecture") or {}).get("templates", []),
                scope="仅记录合流向本机 CLI 指定的模型和本项目研发调用。需求对话另计，实际计费以服务商为准。",
                requests=len(rows), cli=sum(r[3] == "cli" for r in rows), roles=records,
                sources=state["test_summary"]["api"]["source_hash"], spec=state["spec_hash"],
                limits="本地模拟教师与财务，使用虚构数据，不连接真实学校账户或支付。" if state["variant"]=="finance"
                       else "本地模拟身份与交易，不提供真实支付和物流。浏览器证据仅覆盖桌面宽度。" if not api_only
                       else "仅交付本地模拟交易 API，不提供页面、真实支付和物流。")


def normalize(raw):
    if not isinstance(raw, dict) or set(raw) != {"title", "categories", "items"}:
        raise ValueError("需要标题、分类和带价格的商品。")
    title = _text(raw["title"], "市集标题", 32)
    cats = raw["categories"]
    if not isinstance(cats, list) or not 2 <= len(cats) <= 8:
        raise ValueError("请提供 2 至 8 个分类。")
    cats = [_text(c, "分类", 16) for c in cats]
    if len(set(c.casefold() for c in cats)) != len(cats) or "全部" in cats:
        raise ValueError("分类需唯一且不能叫全部。")
    if not isinstance(raw["items"], list) or not 2 <= len(raw["items"]) <= 12:
        raise ValueError("请提供 2 至 12 件商品。")
    rows, seen = [], set()
    for item in raw["items"]:
        if not isinstance(item, list) or len(item) != 4:
            raise ValueError("每件商品需要名称、分类、说明和以分为单位的价格。")
        name, category, desc, cents = item
        name = _text(name, "商品名称", 40)
        if name.casefold() in seen or category not in cats:
            raise ValueError("样例商品名称需唯一，分类必须来自已定义的选项。")
        if type(cents) is not int or not 1 <= cents <= 100000000:
            raise ValueError("标价应为 1 到 100000000 之间的整数分。")
        rows.append([name, category, _text(desc, "商品说明", 140), cents])
        seen.add(name.casefold())
    return dict(title=title, categories=cats, items=rows)


def profile(api_only, raw, *, revision=1):
    if type(revision) is not int or revision not in (1, 2) or (api_only and revision != 1):
        raise ValueError("当前安装包没有与项目匹配的交易模板版本。")
    catalog = normalize(raw)
    title = catalog["title"]
    files = {"backend/" + n: ROOT / "workflow/exchange" / n for n in ("server.py", "checks.py")}
    if not api_only:
        files.update({"frontend/" + n: ROOT / "frontend/exchange_template" / n
                      for n in ("index.html", "app.js", "style.css")})

    def render(brand, theme):
        if not isinstance(brand, str) or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", brand) or theme not in PALETTE:
            raise ValueError("项目简称或配色无效。")
        data = dict(domain="exchange", brand=brand, api_only=api_only, **catalog)
        result = {k: f.read_text(encoding="utf8") for k, f in files.items()}
        for path, key in (("backend/server.py", "CONFIG"), ("backend/checks.py", "EXPECTED")):
            result[path] = _once(result[path], "^" + key + " = .*", key + " = " + repr(data))
        if not api_only:
            result["frontend/style.css"] = result["frontend/style.css"].replace("#2358ce", PALETTE[theme])
            if revision == 2:
                art = files["frontend/app.js"].with_name("artwork.js").read_text(encoding="utf8")
                app = _once(result["frontend/app.js"], r"^  const svg = document\.createElementNS\(ns, 'svg'\);",
                            "  const artwork = productArtwork(listing);\n"
                            "  if (artwork) { box.append(artwork); return box; }\n"
                            "  const svg = document.createElementNS(ns, 'svg');")
                result["frontend/app.js"] = app + "\n" + art
        return result

    rules = [
        ("商品发布", f"《{title}》初始 {len(catalog['items'])} 件商品逐项对应冻结清单。卖家发布新商品，拒绝未定义分类与无效整数分价格。"
         + ("只交付接口。" if api_only else "可检索名称并按分类筛选。")),
        ("独占下单与取消", "禁止自购，并发下单仅一人成功，金额锁定。仅买家能在交付前取消，取消后可重新购买。"),
        ("交付与收货", "仅订单双方可见。卖家交付后继续锁定，仅买家确认收货后售出。禁止提前、越权和重复操作。"),
        ("事务与持久化", "成功写入和审计同事务。审计失败整笔回滚，重启后商品、订单和流水一致。"),
    ]
    tests = [
        (["test_catalog", "test_publish", "test_validation", "test_origin_and_paths"], ["清单", "检索", "分类", "价格", "发布"]),
        (["test_buy", "test_parallel_buy", "test_cancel"], ["下单", "抢购", "取消"]),
        (["test_handover", "test_confirm", "test_permissions", "test_privacy"], ["交付", "收货", "隔离"]),
        (["test_atomicity", "test_restart"], ["刷新", "审计"]),
    ]
    if api_only:
        tests = [(api, []) for api, _ in tests]
    probe = "独立 HTTP 与重启复核" if api_only else "三身份浏览器交易复核"
    blueprint = [
        ("T1", "商品清单与发布", "数据", "backend/server.py", [], [1, 4]),
        ("B1", "独占下单与取消恢复", "订单", "backend/server.py", ["T1"], [2, 4]),
        ("B2", "订单隔离与双向交接", "履约", "backend/server.py", ["B1"], [3, 4]),
        ("T3", "竞争、越权与事务回滚", "测试", "backend/checks.py", ["B2"], [1, 2, 3, 4]),
    ]
    if not api_only:
        blueprint.append(("T4", "商品市场与个人订单", "前端", "frontend/index.html · app.js · style.css",
                          ["B2"], [1, 2, 3, 4]))
    blueprint.extend([
        ("T5", probe, "验收", "独立临时数据库", ["T3"] if api_only else ["T3", "T4"], [1, 2, 3, 4]),
        ("T6", "归档与冷启动", "复核", "交付包", ["T5"], [1, 2, 3, 4]),
    ])
    launcher = "启动接口.cmd" if api_only else "启动应用.cmd"
    api = ["GET /api/dashboard", "POST /api/listings", "POST /api/listings/{id}/buy",
           *["POST /api/orders/{id}/" + action for action in ("cancel", "handover", "confirm")]]
    guide = f"""# {title}

在 solution 目录双击 {launcher} 或运行 python backend/server.py。需要 Python 3.11 或更高版本。
{"此版本仅提供 API，根路径返回 404。" if api_only else "在浏览器打开终端打印的地址，通过身份菜单切换买家与卖家。"}
默认数据库位于用户目录 .heliu 下，按产品配置区分。可用 --db 指定独立文件。
在临时数据库中复验请运行 python backend/checks.py。

## 走一笔交易

1. alice 发布商品。bob 下单，chen 不能抢购，也看不到这笔订单。
2. bob 取消，商品恢复可售。再次购买，保留已取消的历史订单。
3. alice 交付，bob 确认收货。售出的商品不能再次购买。以上六次写入各增加一笔审计。

## 接口

请求头 X-User 取 alice、bob 或 chen。仅限本机使用模拟身份，没有真实认证、支付与物流。
GET /api/dashboard 返回配置、商品、本人参与的订单和审计总数。
POST /api/listings 提交 JSON 字段 title、category、description、price_cents。
分类可选{'、'.join(catalog['categories'])}，价格为 1 至 100000000 整数分。
其他 POST 发送空 JSON 对象。将下列路径中的 id 替换为对应商品或订单编号。

{chr(10).join('- ' + path for path in api[2:])}
"""
    return SimpleNamespace(domain="exchange", api_only=api_only, catalog=catalog,
        render=render, PALETTE=PALETTE, BRAND="拾光", FILES=files, FLOW="发布 → 独占下单 → 卖家交付 → 买家收货",
        SCOPE=title + (" · 仅接口" if api_only else " · 前后端分离") + " · SQLite · 本机模拟买卖双方，无真实认证、支付与物流",
        REQUIREMENTS=rules, TESTS=tests, BLUEPRINT=blueprint, API=api, LAUNCHER=launcher, GUIDE=guide,
        CONTROLS=["以分保存成交价", "单件商品不可超卖", "交付与收货分权", "业务和审计同事务"],
        TITLES=["交易边界", "同类产品与交接设计", "冻结商品与交易规则", "按交易依赖编排", "权限和异常审查",
                "装配交易服务", "并发与回滚验证", probe, "逐条复核交易证据", "解压与冷启动复验"])
