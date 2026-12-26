"""Resolve a user's component edits against the selected version, before routing."""
from copy import deepcopy
import re


GUIDE = """已有同领域项目时，先对照当前版本，只声明本轮用户明确要求的变更。
前后端分离和纯接口项目继续用 build。architecture.edits 是变更字段数组，可选 catalog、analytics、
brand、theme。未要求变动的字段不列入 edits，不要重新起名、重新配色、改写样例或丢掉统计。
改清单时给出完整 catalog，保留未涉及的条目。开启分类占用统计填 analytics 为 category_usage，
移除填 none。品牌简称填 brand（2 至 6 个中文、英文字母或数字）。配色填 theme，资源类可选
blue、indigo、amber，经费报销可选 blue、indigo、ocean。纯接口不设主题。
仅调整产品简称按 brand 处理，资源清单标题属于 catalog。超出已支持组件的要求填入 unmet。
校园经费报销前端支持通过 Taste Mode 重新选型，在细线台账与数据工作台间切换，保留登录与原业务。
重新选择界面风格时用 build，布局写在 brief，不在 edits 中添加 layout。视觉验收随工作台与统计核验。
新项目仅在用户指定简称或主题时提供 brand、theme，不要伪造已有项目。"""


def redesign(message):
    for clause in re.split(r"[，,。；;\n]", message):
        if re.search(r"不要|无需|不必|不需要|不换|不改|保持原|沿用原", clause):
            continue
        if re.search(r"(?:更换|换|重新设计|重做|重新选|切换|改为|改成|重选|改版).{0,20}"
                     r"(?:界面风格|视觉风格|UI风格|UI设计|布局|细线台账|数据工作台|前端界面|前端风格)"
                     r"|(?:UI风格|界面风格|视觉风格|布局).{0,10}(?:换一种|重新选|改版|重做|重选)",
                     re.sub(r"\s+", "", clause), re.I):
            return True
    return False


def resolve(proposal, previous, message):
    """Missing fields mean unchanged. Nulls and an explicit removal are distinct."""
    if not isinstance(proposal, dict) or proposal.get("kind") not in ("split_web", "rest_api"):
        return proposal
    data = deepcopy(proposal)
    domain = data.get("domain")
    old = (previous or {}).get("architecture") or {}
    old_domain = "campus_expense" if (previous or {}).get("variant") == "finance" else old.get("domain")
    if (not previous or previous.get("variant") not in ("resource", "rest", "finance")
            or not domain or domain != old_domain):
        return data
    edits = data.get("edits", [])
    if not isinstance(edits, list) or any(k not in ("analytics", "catalog", "brand", "theme") for k in edits):
        raise ValueError
    edits = set(edits)
    if not isinstance(data.get("unmet"), list):
        raise ValueError
    # If the user specifically confines the change, ignore other model-generated edits.
    only = re.search(r"(?:只|仅)(?:需|需要|要)?(?:改动|改|修改|调整|优化|换|更换|增加|新增|加|移除|去掉)(?:一下)?(?:项目|产品|页面|一个)?"
                     r"(主题色?|配色|颜色|简称|品牌名?|分类占用统计|分类统计|资源清单|清单)", message)
    if only and not re.search(r"以及|同时|并且|和|、|还有|另外", message):
        word = only.group(1)
        edits = {"catalog" if "清单" in word else "analytics" if "统计" in word else
                 "brand" if word.startswith(("品牌","简称")) else "theme"}
    if "analytics" in edits and data.get("analytics") is None:
        if re.search(r"去掉|删除|移除|不要|取消|关闭|不需要", message):
            data["analytics"] = "none"
        elif re.search(r"增加|新增|加上|开启|启用|添加|只加", message):
            data["analytics"] = "category_usage"
        else:
            data["unmet"].append("请确认是否启用分类占用统计。")
    for key in ("catalog", "analytics", "theme", "brand"):
        if key == "theme" and data["kind"] == "rest_api":
            if key in edits:
                data.setdefault("unmet", []).append("纯接口工程没有可调整的页面主题。")
            data.pop(key, None)
            continue
        if key in edits:
            if key != "analytics" and data.get(key) is None:
                data.setdefault("unmet", []).append("需要明确本次要修改的" +
                    {"theme":"配色","brand":"品牌简称","catalog":"资源清单"}[key] + "。")
            continue
        value = previous.get(key, old.get(key)) if key in ("theme","brand") else old.get(key)
        if value is not None:
            data[key] = deepcopy(value)
        else:
            data.pop(key, None)
    return data


def appearance(data, memo, gaps):
    if "brand" in data:
        if isinstance(data["brand"], str) and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", data["brand"]):
            memo["brand"] = data["brand"]
        else:
            gaps.append("品牌简称需为 2 至 6 个中文、英文字母或数字。")
    if "theme" in data:
        themes = ("blue","indigo","ocean") if memo["domain"] == "campus_expense" else ("blue","indigo","amber")
        if memo["kind"] == "rest_api":
            gaps.append("纯接口工程没有可调整的页面主题。")
        elif data["theme"] not in themes:
            gaps.append("当前工程支持的主题有 " + "、".join(themes) + "。")
        else:
            memo["theme"] = data["theme"]
