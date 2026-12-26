"""Separate explicit constraints, planner suggestions and verifiable commitments."""
from hashlib import sha256
import re


_PRODUCTION = {
    "移动端适配": r"手机端|移动端|手机浏览|适配手机|兼容手机|手机.{0,3}适配|手机.{0,3}浏览|移动设备",
    "真实认证": r"实名验证|注册登录|真实(?:认证|登录|身份认证)|用户注册|账号登录",
    "真实资金操作": r"在线支付|微信支付|支付宝支付|支付网关|(?:真实|正式|生产)(?:支付|转账|银行|打款)",
}
_MARKET = {
    "物流跟踪": r"物流跟踪|物流追踪|快递查询",
    "即时通信": r"即时聊天|在线聊天|买卖双方私聊",
    "上传商品图片": r"图片上传|上传(?:商品)?图片|上传(?:商品)?照片",
}
_NEGATIVE = re.compile(r"不需要|不用|无需|不要|不含|暂不|不做|不涉及|不接入|未接入|不支持|不提供|不包含|不考虑|排除|不要求|暂缓")
_CLAUSES = re.compile(r"[，,。；;\n]|但(?:是)?|只(?:要|需)|(?:同时|还|且)(?:需要|要|支持)")


def _requirements(text, rules):
    result = set()
    for clause in _CLAUSES.split(text):
        for label, pattern in rules.items():
            for hit in re.finditer(pattern, clause):
                before = clause[:hit.start()]
                if _NEGATIVE.search(before) or re.match(r"\s*(?:暂时)?(?:不需|不用|不做|不考虑|暂不)", clause[hit.end():]):
                    continue
                result.add(label)
    return sorted(result)


def bind(memo, message, brief):
    """Store classifications, never a second copy of private dialogue in a ZIP."""
    rules = dict(_PRODUCTION)
    if memo["domain"] == "campus_expense" and memo.get("finance_login"):
        # Only the local teaching accounts are supported, never institutional SSO or registration.
        rules["真实认证"] = (r"实名验证|注册登录|真实(?:认证|登录|身份认证)|用户注册|"
                              r"(?:真实|学校|校园统一|正式|生产|第三方)账号登录|单点登录|统一身份认证")
    if memo["domain"] == "exchange":
        rules.update(_MARKET)
    explicit = _requirements(message, rules)
    promised = _requirements("\n".join(memo["acceptance"] + memo["operations"]), rules)
    if explicit:
        memo["unmet"].append("你明确要求的以下能力尚无可执行的验收路径，请先确认范围。" + "、".join(explicit))
    conflicting = sorted(set(promised) - set(explicit))
    if conflicting:
        memo["unmet"].append("方案将未支持的能力列为必验项，请先调整方案。" + "、".join(conflicting))
    memo["boundary"] = dict(
        version=1, request_sha256=sha256(message.encode("utf8")).hexdigest(),
        target="本机 REST API，不含页面" if memo["kind"] == "rest_api" else "桌面浏览器、本地服务与 SQLite",
        exclusions=sorted(rules), suggestions=_requirements(brief, rules),
        policy="按冻结条款和用户明确的约束验收。模型扩写的建议不能单独触发返修。越权、数据损坏或明确要求遗漏仍需阻塞。")
