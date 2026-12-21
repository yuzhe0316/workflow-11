"""A typed register with editor/reader access, totals and conflict detection."""
from copy import deepcopy
from types import SimpleNamespace
import re

from .adaptive_profile import _text, _once
from .resource import ROOT, PALETTE


def openapi(profile, brand):
    """Describe only operations implemented by the shipped registry."""
    c = profile.catalog
    positive = dict(type="integer", minimum=1)
    natural = dict(type="integer", minimum=0)

    def obj(**props):
        return dict(type="object", required=list(props), properties=props, additionalProperties=False)

    def array(items):
        return dict(type="array", items=items)

    def body(schema):
        return {"application/json": {"schema": schema}}

    def choices(items):
        return dict(type="string", enum=items)

    fields = dict(name=dict(type="string", title=c["name_label"], minLength=1, maxLength=32),
                  category=choices(c["categories"]), status=choices(c["statuses"]),
                  value=dict(natural, maximum=1000000, title=c["value_label"]+"（"+c["value_unit"]+"）"))
    record = obj(id=positive, version=positive, **fields)
    config = {k:choices([v]) for k,v in dict(c,brand=brand).items() if isinstance(v,str)}
    dashboard = obj(config=obj(categories=array(fields["category"]), statuses=array(fields["status"]), **config),
                    records=array(record), summary=array(obj(category=fields["category"], count=natural, total=natural)),
                    audit_count=natural)
    paths = {}
    operations = [
        ("查看清单和分类汇总", None, dashboard),
        ("新增记录", obj(**fields), record),
        ("更新记录", obj(version=positive, **fields), record),
        ("删除记录", obj(version=positive), obj(id=positive,deleted=dict(type="boolean",enum=[True]))),
    ]
    for endpoint,(title,request,response) in zip(profile.API,operations,strict=True):
        method, path = endpoint.split()
        users = ["admin","viewer"] if request is None else ["admin"]
        params = [{"name":"X-User", "in":"header", "required":True, "schema":choices(users)}]
        if "{id}" in path:
            params.append({"name":"id", "in":"path", "required":True, "schema":positive})
        status = "201" if path == "/api/records" else "200"
        responses = {status:dict(description=title+"成功",content=body(response)),
                     "403":dict(description="身份无效或无写入权限"),
                     "503":dict(description="数据库暂时不可用")}
        op = dict(summary=title,parameters=params,responses=responses)
        if request is not None:
            op["requestBody"] = dict(required=True,content=body(request))
            responses.update({"400":dict(description="输入不符合字段约束"),
                              "409":dict(description="名称重复或版本已过期，需重新查询"),
                              "415":dict(description="需使用 application/json")})
            if "{id}" in path:
                responses["404"] = dict(description="记录不存在")
        paths[path] = {method.lower():op}
    return dict(openapi="3.0.3", info=dict(title=c["title"], version="1.0.0",
                description="本机教学服务。X-User 仅模拟身份，不提供真实认证。"),
                servers=[dict(url="http://127.0.0.1:8765")], paths=paths)


def _choices(values, label):
    if type(values) is not list or not 2 <= len(values) <= 8:
        raise ValueError(label + "需有 2 至 8 项")
    result = [_text(v, label, 16) for v in values]
    if len({v.casefold() for v in result}) != len(result) or "全部" in result:
        raise ValueError(label + "不能重复或包含“全部”")
    return result


def normalize(raw):
    limits = {"title":32, "unit":10, "name_label":16, "value_label":16, "value_unit":8}
    if type(raw) is not dict or set(raw) != set(limits) | {"categories","statuses","items"}:
        raise ValueError("请提供表名、记录称谓、名称与数值列名、计量单位、分类、状态和模拟记录")
    data = {k:_text(raw[k], k, n) for k,n in limits.items()}
    if data["name_label"] == data["value_label"]:
        raise ValueError("名称和数值列需要不同的列名")
    data["categories"] = _choices(raw["categories"], "分类")
    data["statuses"] = _choices(raw["statuses"], "状态")
    if type(raw["items"]) is not list or not 2 <= len(raw["items"]) <= 16:
        raise ValueError("需有 2 至 16 条虚构记录")
    items, seen = [], set()
    for row in raw["items"]:
        if type(row) is not list or len(row) != 4:
            raise ValueError("每行依次填写名称、分类、状态和一个非负整数")
        name = _text(row[0], "记录名称", 32)
        if name.casefold() in seen:
            raise ValueError("请为每条记录设置唯一名称")
        if row[1] not in data["categories"] or row[2] not in data["statuses"]:
            raise ValueError("记录使用了未定义的分类或状态")
        if type(row[3]) is not int or not 0 <= row[3] <= 1000000:
            raise ValueError("数值必须是 0 至 1000000 的整数")
        seen.add(name.casefold())
        items.append([name, *row[1:]])
    return dict(data, items=items)


def profile(api_only, raw):
    catalog = normalize(raw)
    title, unit, name, value, measure = (catalog[k] for k in ("title","unit","name_label","value_label","value_unit"))
    files = {"backend/" + n:ROOT / "workflow/registry" / n for n in ("server.py","checks.py")}
    if not api_only:
        files.update({"frontend/" + n:ROOT / "frontend/registry_template" / n
                      for n in ("index.html","style.css","app.js")})

    def render(brand, theme):
        if not isinstance(brand, str) or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", brand) or theme not in PALETTE:
            raise ValueError("项目简称或配色无效。")
        data = dict(domain="registry", brand=brand, api_only=api_only, **catalog)
        result = {path:file.read_text(encoding="utf8") for path,file in files.items()}
        for path, key in (("backend/server.py","CONFIG"), ("backend/checks.py","EXPECTED")):
            result[path] = _once(result[path], "^" + key + " = .*", key + " = " + repr(data))
        if not api_only:
            result["frontend/style.css"] = result["frontend/style.css"].replace("#2358ce", PALETTE[theme])
        return result

    rules = [
        (unit + "清单", f"《{title}》的 {len(catalog['items'])} 条初始记录逐项对应{name}、分类、状态、{value}（{measure}）。"
         + ("接口返回全部记录与字段定义。" if api_only else "支持名称检索和状态筛选。")),
        ("登记、变更与删除", f"管理员可增改删{unit}，重名和过期版本必须拒绝。并发修改只能有一次成功。"),
        ("访问与输入控制", f"只读身份不能写入，未知身份须拒绝。{value}限 0 至 1000000 整数，不能使用未定义分类或状态。"),
        ("汇总与审计", f"按分类核对条数和{value}总和，空分类保留为零。审计失败整笔回滚，重启后保留变更。"
         + ("" if api_only else "点击分类查看对应记录。")),
    ]
    tests = [
        (["test_catalog","test_origin_and_paths"], ["清单","检索","状态筛选"]),
        (["test_create","test_duplicate","test_update","test_delete","test_concurrent"], ["新增","修改","删除"]),
        (["test_permissions","test_validation"], ["非法值","只读"]),
        (["test_summary","test_atomicity","test_restart"], ["分类对账","下钻","审计","刷新"]),
    ]
    if api_only:
        tests = [(api, []) for api, _ in tests]
    access = "仅交付数据接口，根路径返回 404。" if api_only else "浏览器打开终端给出的本机地址，切换管理和只读视角。"
    probe = "独立 HTTP 与重启复验" if api_only else "双角色操作与图表复核"
    blueprint = [
        ("T1", unit+"清单与字段定义", "数据", "backend/server.py", [], [1,3]),
        ("T2", "版本冲突与审计事务", "后端", "backend/server.py", ["T1"], [2,3,4]),
        ("U1", value+"分类汇总", "统计", "backend/server.py", ["T2"], [1,4]),
        ("T3", "写入冲突、角色与回滚", "测试", "backend/checks.py", ["U1"], [1,2,3,4]),
    ]
    if not api_only:
        blueprint.append(("T4", unit+"编辑、筛选与图表", "前端", "frontend/index.html · app.js · style.css",
                          ["U1"], [1,2,3,4]))
    blueprint.extend([
        ("T5", probe, "验收", "独立临时数据库", ["T3"] if api_only else ["T3","T4"], [1,2,3,4]),
        ("T6", "证据复核与解压", "复核", "契约与版本", ["T5"], [1,2,3,4]),
    ])
    launcher = "启动接口.cmd" if api_only else "启动应用.cmd"
    api = ["GET /api/dashboard", "POST /api/records", "POST /api/records/{id}/update", "POST /api/records/{id}/delete"]
    rows = "\n".join(f"| {n} | {c} | {s} | {v} |" for n,c,s,v in catalog["items"])
    guide = f"""# {title}

在 solution 目录运行 python backend/server.py 或双击 {launcher}。需要 Python 3.11 以上。{access}
默认数据库位于用户目录 .heliu 下，按产品配置区分。可用 --db 指定独立测试文件。
使用 python backend/checks.py 可在临时库执行回归检查。

## 接口

可导入同目录的 openapi.json 查看字段类型、可选值、响应和错误码。更换端口后同步修改客户端的服务地址。
请求头 X-User 使用 admin 或 viewer。两者均为模拟身份，只允许 admin 修改记录。请勿录入真实个人信息。
GET /api/dashboard 返回 config、records、按分类排列的 summary 和 audit_count。
写入使用 JSON，设置 Content-Type 为 application/json。

| 路径 | 请求 | 成功响应 |
| --- | --- | --- |
| POST /api/records | name、category、status、value | 201 和记录 |
| POST /api/records/{{id}}/update | 四个字段及当前 version | 200 和更新后的记录 |
| POST /api/records/{{id}}/delete | 当前 version | 200 |

分类可选{'、'.join(catalog['categories'])}。状态可选{'、'.join(catalog['statuses'])}。
{value}是 0 到 1000000 的整数。重复名称或版本冲突返回 409，重新查询后核对再提交。

## 模拟数据

| {name} | 分类 | 状态 | {value}（{measure}） |
| --- | --- | --- | --- |
{rows}
"""
    return SimpleNamespace(domain="registry", api_only=api_only, catalog=deepcopy(catalog),
        render=render, PALETTE=PALETTE, BRAND="明册", FILES=files, FLOW=f"检索{unit} → 登记与修订 → 分类对账 → 审计复核",
        SCOPE=f"{title} · "+("仅接口" if api_only else "页面与接口")+" · SQLite · 模拟管理员与只读身份",
        REQUIREMENTS=rules, TESTS=tests, BLUEPRINT=blueprint, API=api, LAUNCHER=launcher, GUIDE=guide,
        CONTROLS=["只读角色不可写入","过期版本不可覆盖当前记录","按明细重算分类汇总","审计与业务写入同事务"],
        TITLES=[unit+"业务边界","同类产品与数据设计","冻结字段和验收规则","模块与依赖","角色与事务审查",
                "装配"+unit+"管理服务","并发与事务回归",probe,"证据审查","解压与冷启动复验"])
