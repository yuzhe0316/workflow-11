"""Assemble a local resource API, optionally with a browser client, from trusted profiles."""
import json
from pathlib import Path
import re
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PALETTE = {"blue": "#2358ce", "indigo": "#6040bc", "amber": "#a24711"}
ROOMS = [
    ["向阳厅", "会议室", "南楼 2F · 12 人 · 视频会议"],
    ["松间", "讨论室", "北楼 3F · 4 人 · 双面白板"],
    ["云台", "会议室", "南楼 6F · 18 人 · 无线投屏"],
    ["拾光", "工作室", "西楼 2F · 6 人 · 柔光设备"],
    ["北辰", "讨论室", "北楼 5F · 6 人 · 高清显示器"],
    ["澄明", "工作室", "西楼 1F · 8 人 · 可移动桌板"],
]
ITEMS = [
    ["胶片相机", "影像", "¥380 · 九成新 · 含肩带"],
    ["实木书架", "家居", "¥125 · 八成新 · 自提"],
    ["开放式耳机", "数码", "¥220 · 九成新 · 含收纳盒"],
    ["手动定焦镜头", "影像", "¥460 · 八成新 · 含遮光罩"],
    ["阅读灯", "家居", "¥85 · 近全新 · 暖光"],
    ["机械键盘", "数码", "¥190 · 九成新 · 静音轴"],
]
TERMS = {
    "reservation": dict(context="空间预约", title="会议室日程", search="搜索名称、楼层或设备", counter=" 个空间　/　未来 7 天",
                        empty="选一个空闲时段", hint="每个时段为 1 小时，确认后计入个人预约。", submit="确认预约", records="我的预约"),
    "marketplace": dict(context="二手集市", title="好物清单", search="搜索名称或成色", counter=" 件物品　/　同城自提",
                        empty="挑一件好物", hint="确认后将为你保留，不涉及付款。", submit="确认下单", records="我的订单",
                        detail="仅此一件 · 线下自提", active="可预订", taken="已预订"),
}


def profile(domain, api_only):
    if domain not in ("reservation", "marketplace") or type(api_only) is not bool:
        raise ValueError("未知资源规则或交付方式。")
    timed = domain == "reservation"
    product = "会议室分时预约" if timed else "二手商品独占预订"
    brand_default = "时序" if timed else "复用集"
    listing = "空间与时段" if timed else "商品与库存"
    action = "预约" if timed else "下单"
    exclusive = "同一空间的同一时段只允许一笔有效预约，其他时段可订。" if timed else "同件商品只允许一笔有效预订单，不能另造库存。"
    check = "独立 HTTP 复验" if api_only else "双用户浏览器实测"
    files = {f"backend/{n}": ROOT / "workflow/resource" / n for n in ("server.py", "checks.py")}
    if not api_only:
        files.update({f"frontend/{n}": ROOT / "frontend/resource_template" / n for n in ("index.html", "style.css", "app.js")})

    def render(brand, theme):
        if not isinstance(brand, str) or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", brand) or theme not in PALETTE:
            raise ValueError("项目简称或主题无效。")
        config = dict(domain=domain, brand=brand, api_only=api_only, timed=timed,
                      hours=[9, 10, 11, 13, 14, 15, 16, 17] if timed else [],
                      users={"alice": "林墨", "bob": "周语"} if timed else {"alice": "程小安", "bob": "许禾"},
                      resources=ROOMS if timed else ITEMS)
        sources = {n: p.read_text(encoding="utf8") for n, p in files.items()}
        # A model can only choose validated data. Source code and assertions are fixed locally.
        server, count = re.subn(r"^CONFIG = .*", lambda _: "CONFIG = " + repr(config),
                                sources["backend/server.py"], flags=re.M)
        if count != 1:
            raise ValueError("缺少资源配置。")
        sources["backend/server.py"] = server
        checks = sources["backend/checks.py"]
        checks = checks.replace('DOMAIN = "reservation"', "DOMAIN = " + repr(domain))
        checks = checks.replace('DOMAIN == "reservation"', str(timed)).replace("API_ONLY = False", "API_ONLY = " + repr(api_only))
        sources["backend/checks.py"] = checks
        if not api_only:
            client = sources["frontend/app.js"]
            if timed:
                client = re.sub(r"const artwork = \[.*?\n\];", "const artwork = [];", client, flags=re.S)
            terms = json.dumps(TERMS[domain], ensure_ascii=False)
            sources["frontend/app.js"] = re.sub(r"^const terms = .*", lambda _: "const terms = " + terms + ";", client, flags=re.M)
            sources["frontend/index.html"] = sources["frontend/index.html"].replace("时序", brand)
            sources["frontend/style.css"] = sources["frontend/style.css"].replace("#2358ce", PALETTE[theme])
        return sources

    requirements = [
        (listing, "显示可用状态与分类，拒绝非法编号、无效选项和未知模拟身份。"),
        (action + "与并发", exclusive + "并发写入只有一次成功。"),
        ("本人记录与取消", "仅查看本人的记录，仅本人能取消。取消后释放占用，重复取消必须拒绝。"),
        ("审计与重启", "审计失败时全部回滚，重启后保留有效记录与占用状态。"),
    ]
    tests = [
        (["test_catalog", "test_validation", "test_origin_and_paths"], ["清单", "检索"]),
        (["test_create", "test_duplicate", "test_parallel", "test_rule"], ["确认", "占用"]),
        (["test_owner", "test_cancel"], ["权限", "取消"]),
        (["test_atomicity", "test_restart"], ["刷新"]),
    ]
    if api_only:
        tests = [(api, []) for api, _ in tests]
    rules = "空间时段冲突" if timed else "唯一库存占用"
    channel = "HTTP 接口" if api_only else "前端页面、HTTP 接口"
    blueprint = [
        ("T1", listing + "查询", "后端", "backend/server.py", [], [1, 3]),
        ("T2", rules + "与取消", "事务", "backend/server.py", ["T1"], [2, 3, 4]),
        ("T3", "模拟角色与回归", "测试", "backend/checks.py", ["T2"], [1, 2, 3, 4]),
    ]
    if not api_only:
        blueprint.append(("T4", "周历与个人预约" if timed else "商品清单与个人订单", "前端",
                          "frontend/index.html · app.js · style.css", ["T1"], [1, 2, 3]))
    blueprint += [
        ("T5", check, "验收", "独立临时数据库", ["T3"] if api_only else ["T3", "T4"], [1, 2, 3, 4]),
        ("T6", "证据复核与解压", "复核", "契约与版本", ["T5"], [1, 2, 3, 4]),
    ]
    launch = "启动接口.cmd" if api_only else "启动应用.cmd"
    instruction = "仅交付 JSON API，根路径返回 404。" if api_only else "浏览器打开服务输出的本机地址即可操作。"
    choice = "明日起七天内的整小时时段，按本机日期计算" if timed else "唯一库存标识 only"
    scope = f"{product} · {channel}与 SQLite · 仅模拟身份和数据"
    guide = f"""# {product}

在 solution 目录运行 python backend/server.py 或双击 Windows 下的 {launch}。需 Python 3.11 或以上。
{instruction}
默认数据库位于用户目录 .heliu 下，按产品配置区分。可追加 --port 0 --db local.sqlite3 指定临时端口及独立数据文件。
运行 python backend/checks.py 可在独立数据库中复测接口、并发、回滚和重启。

## 接口使用

所有请求设置 X-User 为 alice 或 bob。写操作另需 Content-Type 为 application/json。

1. GET /api/dashboard 返回 resources 清单及本人的 bookings。选择首个可用 slots 条目。
2. POST /api/bookings 提交 resource_id 整数和 slot 字符串。slot 取所选条目的 id，表示{choice}。
3. 成功返回 201 与记录 id，重复提交返回 409。{exclusive}
4. POST /api/bookings/{{id}}/cancel 提交空 JSON 对象。本人取消成功返回 200，他人取消返回 403。

身份可自行切换，仅限本机学习。没有真实认证、外部服务或生产部署能力。请勿录入真实个人信息。
"""
    return SimpleNamespace(
        FILES=files, PALETTE=PALETTE, BRAND=brand_default, SCOPE=scope, REQUIREMENTS=requirements,
        TITLES=[product + "与范围", "场景与角色设计", "冻结验收契约", "任务与依赖", rules + "检查",
                "装配" + channel, "并发与事务回归", check, "证据审查", "冷启动复验"],
        BLUEPRINT=blueprint, TESTS=tests, FLOW=f"查询{listing} → {action} → 本人查看与取消 → 释放占用",
        API=["GET /api/dashboard", "POST /api/bookings", "POST /api/bookings/{id}/cancel"],
        CONTROLS=[rules, "仅本人取消", "并发唯一约束", "审计同事务"],
        LAUNCHER=launch, GUIDE=guide, domain=domain, api_only=api_only, render=render,
    )

