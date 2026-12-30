"""Route structured model calls per workflow seat. Offline templates stay deterministic."""

from copy import copy
from functools import partial
from hashlib import sha256
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request
from uuid import uuid4

from .local_driver import LocalDriver, drivers
from .model_discovery import cli_identity, import_fields, matching_service
from .native_agents import CODEX_SANDBOX, codex_catalog
from .provider import AnthropicMessagesProvider, ChatCompletionsProvider, DemoProvider, ProviderError, _open_request


# Stage-qualified keys disambiguate product/technology in planning, QA and the older workflow.
_GROUPS = (
    ("meeting", "方案讨论", {"product": "产品设计", "architect": "技术架构", "challenger": "独立质疑"}),
    ("spec", "需求规格", {"designer": "规格汇总"}),
    ("planning", "任务编排", {"pm": "任务拆解", "scheduler": "依赖排期", "estimator": "工时估算"}),
    ("design_review", "设计评审", {"test_lead": "测试规划", "risk_manager": "风险评估", "reviewer": "设计审查"}),
    ("coding", "编码与返修", {"markup": "页面结构", "style": "视觉样式", "logic": "交互逻辑"}),
    ("e2e_test", "验收设计", {"flows": "主流程验收", "edges": "异常边界"}),
    ("review", "质量审查", {"product": "需求覆盖", "technology": "交互逻辑", "security": "安全与数据边界"}),
    ("legacy", "六阶段流程", {"product": "产品与用户", "technology": "技术与可行性", "evidence": "证据与资源",
                         "challenger": "独立质疑", "recorder": "记录与整合", "user": "用户与验收"}),
)
ROLES = {f"{node}.{role}": {"name": name, "group": group}
         for node, group, seats in _GROUPS for role, name in seats.items()}
WEB_ROLES = tuple(r for r in ROLES if not r.startswith("legacy."))
LIVE_MODES = ("deepseek", "compatible")


def _string(value, field, limit, *, empty=False):
    if not isinstance(value, str) or (not empty and not value.strip()) or len(value) > limit or "\0" in value:
        raise ValueError(f"请检查{field}，最多 {limit} 个字符。")
    return value.strip()


def _flag(value):
    if not isinstance(value, bool):
        raise ValueError("开关值必须是布尔值。")
    return value


def _address(value):
    value = _string(value, "API 地址", 640).rstrip("/")
    if any(c in value for c in "\\?#@") or not value.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ValueError("API 地址不能包含空格、用户信息、查询参数或片段。")
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError("API 地址或端口格式无效。") from None
    if not host or "%" in parts.netloc or port == 0 or parts.netloc.endswith(":"):
        raise ValueError("请填写完整的 API 地址。")
    local = host in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError("远程服务必须使用 HTTPS，回环地址可使用 HTTP。")
    # Reject ambiguous URL authorities before urllib or an HTTP proxy processes them.
    authority = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    if parts.netloc.lower() != authority:
        raise ValueError("API 服务主机名或端口无效。")
    return value, local


def _service(config, service_id, *, enabled=False):
    service = next((s for s in config.get("services", []) if s["id"] == service_id), None)
    if not service:
        raise ValueError("API 服务不存在，请刷新配置。")
    if enabled and not service["enabled"]:
        raise ValueError("该 API 服务已停用，请先启用或更换服务。")
    return service


def _available(config, item):
    service = _service(config, item, enabled=True)
    if service.get("transport") == "cli" and service["driver"] not in drivers():
        raise ValueError("原 CLI 适配器已不可用，请先修复接入或选择其他服务。")


def _repairs(config, allowed):
    """Preview only. Discovery must never silently reauthorize a changed binary."""
    groups = {}
    for row in config.get("services", []):
        key = cli_identity(row, allowed)
        if key and allowed.get(key[0], {}).get("native"):
            groups.setdefault(key, []).append(row)
    bound = {b["service"] for b in config.get("bindings", {}).values()}
    plans = {}
    for (driver, _), rows in groups.items():
        if len(rows) == 1 and rows[0]["driver"] == driver:
            continue
        keep = max(rows, key=lambda s: (s["id"] == config.get("default"), s["id"] in bound,
                                        s["driver"] == driver))
        ids = [s["id"] for s in rows]
        plan = {"driver": driver, "ids": ids, "keep": keep["id"]}
        plans.update(dict.fromkeys(ids, plan))
    return plans


def _move_bindings(config, old_ids, replacement):
    if config.get("default") in old_ids:
        config["default"] = replacement
    for binding in config["bindings"].values():
        if binding["service"] in old_ids:
            binding["service"] = replacement


def _repair(config, item, preview):
    plan = _repairs(config, drivers()).get(item)
    if not plan or plan != preview or plan["keep"] != item:
        raise ValueError("适配器或服务已变化，请重新检测后确认修复。")
    keep = _service(config, item)
    removed = set(plan["ids"]) - {item}
    keep["driver"] = plan["driver"]
    # A saved project may refer to a secondary service by its original ID.
    # Keep those IDs for project lookup only, never for editing or deleting.
    aliases = set(keep.get("aliases", []))
    for old_id in removed:
        aliases.add(old_id)
        aliases.update(_service(config, old_id).get("aliases", []))
    if aliases:
        keep["aliases"] = sorted(aliases)
    _move_bindings(config, removed, item)
    config["services"] = [s for s in config["services"] if s["id"] not in removed]


def _draft(config, data):
    if {"command", "argv", "args", "cwd", "env", "executable", "shell"} & data.keys():
        raise ValueError("不能在网页提交本机命令或环境。请先在本机授权适配器。")
    old = _service(config, data["id"]) if data.get("id") else {}
    fields = {**old, **data}
    transport = fields.get("transport", "http")
    service = {
        "id": old.get("id") or uuid4().hex,
        "name": _string(fields.get("name"), "服务名称", 80),
        "model": _string(fields.get("model"), "模型名称", 120),
        "enabled": _flag(fields.get("enabled", True)),
        "transport": transport,
    }
    key = _string(data.get("key", ""), "API 密钥", 4096, empty=True)
    clear = _flag(data.get("clear_key", False))
    if clear and key:
        raise ValueError("请在清除和替换密钥中选择一种。")
    if transport == "cli":
        driver = _string(fields.get("driver"), "本机适配器", 64)
        if driver not in drivers():
            raise ValueError("请选择本机已授权的 CLI 适配器。")
        if driver.startswith("native-"):
            from .native_agents import validate_model
            validate_model(driver, service["model"])
        if key or old.get("key") and not clear:
            raise ValueError("CLI 不接收 API 密钥，请先明确清除原密钥。")
        return {**service, "driver": driver, "url": "", "key": "", "json_mode": True, "project_tokens": None}
    if transport != "http":
        raise ValueError("请选择 HTTP 或本机 CLI。")
    protocol = fields.get("protocol", "openai")
    if protocol not in ("openai", "anthropic"):
        raise ValueError("请选择 Chat Completions 或 Anthropic Messages 协议。")
    url, local = _address(fields.get("url"))
    if ((protocol == "anthropic" and url.endswith("/chat/completions"))
            or (protocol == "openai" and url.endswith("/messages"))):
        raise ValueError("API 地址和请求协议不匹配，请检查服务设置。")
    if not key and not clear:
        if old.get("key") and (old["url"] != url or old.get("protocol", "openai") != protocol):
            raise ValueError("地址或协议已更改，请重新输入密钥或明确清除旧密钥。")
        key = old.get("key", "")
    if not key and not local:
        raise ValueError("远程模型服务需要填写 API 密钥。")
    if any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("密钥只能包含可见的 ASCII 字符，不能有空格。")
    json_mode = _flag(fields.get("json_mode", True)) and protocol == "openai"
    limit = fields.get("project_tokens")
    if limit is not None and (type(limit) is not int or not 1024 <= limit <= 131072):
        raise ValueError("项目输出上限需为 1024 至 131072 之间的整数，或留空使用自动设置。")
    return {**service, "driver": "", "url": url, "protocol": protocol, "json_mode": json_mode,
            "key": key, "project_tokens": limit}


def _client(service, timeout=45):
    if service.get("transport") == "cli":
        return LocalDriver(service["driver"], service["model"], timeout)
    endpoint = service["url"].rstrip("/")
    protocol = service.get("protocol", "openai")
    if protocol == "anthropic":
        if not urlsplit(endpoint).path:
            endpoint += "/v1"
        if not endpoint.endswith("/messages"):
            endpoint += "/messages"
        return AnthropicMessagesProvider(endpoint=endpoint, model=service["model"], api_key=service["key"],
                                         json_mode=False, timeout=timeout, project_tokens=service.get("project_tokens"))
    if protocol != "openai":
        raise ValueError("未知 API 协议，请重新选择服务。")
    if not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    return ChatCompletionsProvider(endpoint=endpoint, model=service["model"], api_key=service["key"],
                                   json_mode=service["json_mode"], timeout=timeout, project_tokens=service.get("project_tokens"))


def _model_ids(service):
    """Explicit, read-only model discovery. Don't follow redirects with credentials."""
    if service["transport"] != "http":
        raise ValueError("本机 CLI 请使用该工具支持的模型名称。")
    base = service["url"].rstrip("/")
    for tail in ("/chat/completions", "/messages"):
        if base.endswith(tail):
            base = base[:-len(tail)]
    headers = {"Accept": "application/json"}
    if service["protocol"] == "anthropic":
        if not urlsplit(base).path:
            base += "/v1"
        headers.update({"anthropic-version": "2023-06-01", "x-api-key": service["key"]})
    elif service["key"]:
        headers["Authorization"] = "Bearer " + service["key"]
    try:
        with _open_request(Request(base + "/models", headers=headers), 10) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError
        rows = json.loads(raw)["data"]
        if not isinstance(rows, list):
            raise ValueError
    except HTTPError as exc:
        raise ValueError(f"读取模型列表失败（HTTP {exc.code}），可使用推荐项或手填。") from None
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise ValueError("未能读取模型列表，可使用推荐项或手填。") from None
    ids = []
    for row in rows:
        name = row.get("id") if isinstance(row, dict) else None
        if (isinstance(name, str) and 0 < len(name) <= 120 and name.isprintable() and name.strip()
                and not (service["key"] and service["key"] in name) and name not in ids):
            ids.append(name)
        if len(ids) >= 500:
            break
    if not ids:
        raise ValueError("接口未返回可用模型名称，可手动填写。")
    return ids


def _seat_id(role, payload):
    if payload.get("kind") in ("consult", "conversation"):
        return role
    if payload.get("kind") != "web_project":
        return f"legacy.{role}"
    # Static-validation and release-gate fixes belong to the original file owners.
    node = "coding" if role in ("markup", "style", "logic") else payload.get("node")
    return f"{node}.{role}"


class ModelHub:
    """Load a consistent routing table per call. Disabled bindings never fall back."""

    def __init__(self, store, base_provider, *, offline=False):
        self.store = store
        self.base = DemoProvider() if offline else base_provider
        self.offline = offline
        self.service_id = ""
        self.selected_model = ""
        self.codex_driver = ""
        self.reasoning = ""
        self.permission = "structured"

    def for_run(self, service_id, model, *, reasoning="", permission=""):
        """An explicit @codex run pins every seat. Other overrides only change the fallback."""
        if self.offline:
            raise ValueError("当前为强制离线模式，无法使用模型。")
        chosen = copy(self)
        chosen.service_id = _string(service_id, "服务编号", 80)
        chosen.selected_model = _string(model, "模型名称", 120, empty=chosen.service_id == "@codex")
        if chosen.service_id == "@codex":
            # Match the desktop confirmation check exactly. Never normalize a
            # different string into a privileged permission after that check.
            if service_id != "@codex" or model != chosen.selected_model:
                raise ValueError("请从本机 Codex 模型列表中选择可用模型。")
            if permission not in ("", *CODEX_SANDBOX):
                raise ValueError("无效的 Codex 项目权限。")
            allowed = drivers()
            info = codex_catalog(allowed)
            if not info["available"]:
                raise ValueError("未发现可用的本机 Codex CLI，请先安装并登录。")
            chosen.codex_driver = next(key for key, entry in allowed.items() if entry.get("native") == "codex")
            if not chosen.selected_model:
                chosen.selected_model = ("gpt-6.3-astra" if "gpt-6.3-astra" in info["models"] else info["models"][0])
            chosen.reasoning = reasoning
            chosen.permission = permission or "structured"
            if chosen.selected_model not in info["models"]:
                raise ValueError("请从本机 Codex 模型列表中选择可用模型。")
            if reasoning != "" and reasoning not in info["efforts"][chosen.selected_model]:
                raise ValueError("当前 Codex 模型不支持该推理强度，请刷新后重选。")
            return chosen
        if reasoning != "" or permission not in ("", "structured"):
            raise ValueError("请先选择本机 Codex 再设置推理强度和项目权限。")
        if not chosen.selected_model.isprintable():
            raise ValueError("模型名称包含无效字符。")
        if service_id == "@base":
            if getattr(self.base, "mode", "") != "deepseek" or model not in self.base.model_tiers.values():
                raise ValueError("当前工作区未配置该基础模型。")
            chosen.base = copy(self.base)
            chosen.base.model_tiers = dict.fromkeys(self.base.model_tiers, model)
        else:
            config = self.store.read().get("models", {})
            chosen.service_id = next((s["id"] for s in config.get("services", [])
                                      if s.get("transport") == "cli" and service_id in s.get("aliases", [])),
                                     service_id)
            service = _service(config, chosen.service_id, enabled=True)
            if service.get("transport") == "cli" and model != service["model"]:
                raise ValueError("本机 CLI 的模型已变更，请刷新或在设置中编辑。")
        return chosen

    @property
    def mode(self):
        return self._mode(self.store.read().get("models", {}))

    def _mode(self, config):
        if not self.offline and (self.service_id == "@codex" or config.get("default") or any(
                binding["service"] for binding in config.get("bindings", {}).values())):
            return "compatible"
        return getattr(self.base, "mode", "demo")

    @property
    def model_tiers(self):
        if self.service_id == "@codex":
            return dict.fromkeys(("economy", "balanced", "strong"), self.selected_model)
        config = self.store.read().get("models", {})
        if config.get("default") and not self.offline:
            return _client(_service(config, config["default"])).model_tiers
        return getattr(self.base, "model_tiers", {})

    @property
    def custom_ready(self):
        return self.public()["custom_ready"]

    def public(self):
        config = self.store.read().get("models", {})
        allowed = drivers()
        codex = codex_catalog(allowed)
        if self.offline:
            codex["available"] = False
        services = [{**{k: s[k] for k in ("id", "name", "url", "model", "enabled", "json_mode")},
                     "project_tokens": s.get("project_tokens"),
                     "transport": s.get("transport", "http"), "driver": s.get("driver", ""),
                     "protocol": s.get("protocol", "openai") if s.get("transport") != "cli" else "",
                     "has_key": bool(s["key"])} for s in config.get("services", [])]
        repairs = _repairs(config, allowed)
        for service, saved in zip(services, config.get("services", [])):
            if service["id"] in repairs:
                service["repair"] = repairs[service["id"]]
            if service["transport"] == "cli":
                service["native"] = allowed.get(service["driver"], {}).get("native", "")
                if saved.get("aliases"):
                    service["aliases"] = saved["aliases"]
        active = {s["id"] for s in services if s["enabled"] and
                  (s["transport"] != "cli" or s["driver"] in allowed)}
        base_mode = getattr(self.base, "mode", "demo")
        if base_mode in LIVE_MODES:
            active.add("")
        if self.service_id == "@codex" and allowed.get(self.codex_driver, {}).get("native") == "codex":
            active.add("@codex")
        default = ("" if self.service_id == "@base" else self.service_id or config.get("default", ""))
        roles = []
        for role_id, labels in ROLES.items():
            binding = config.get("bindings", {}).get(role_id, {})
            service = "@codex" if self.service_id == "@codex" else binding.get("service", "")
            roles.append({"id": role_id, **labels, "service": service, "prompt": binding.get("prompt", ""),
                          "memory": binding.get("memory", ""),
                          "ready": not self.offline and (service or default) in active})
        return {
            "mode": self._mode(config), "offline": self.offline, "codex": codex,
            "drivers": [{"id": key, "name": item["name"]} for key, item in allowed.items()],
            "base": {"mode": base_mode, "model": getattr(self.base, "model_tiers", {}).get("balanced", "")},
            "default": default, "services": services, "roles": roles,
            "custom_ready": all(r["ready"] for r in roles if r["id"] in WEB_ROLES),
        }

    def action(self, data):
        op = data.get("action")
        # Re-check the selected source before the write lock, then deduplicate
        # inside the transaction. No probe and no role assignment on import.
        discovered = _draft({}, import_fields(data)) if op == "import" else None
        if op == "list_models":
            if self.offline:
                raise ValueError("当前为强制离线模式，无法读取模型列表。")
            service = _draft(self.store.read().get("models", {}), {**data, "model": "discovery"})
            return {"models": _model_ids(service)}
        if op == "probe":
            if self.offline:
                raise ValueError("当前为强制离线模式，无法发送试连请求。")
            service = _draft(self.store.read().get("models", {}), data)
            if not service["enabled"]:
                raise ValueError("请先启用此服务再试连。")
            try:
                driver = service.get("driver", "")
                timeout = 30 if service["transport"] == "http" else 12
                if driver.startswith("native-codex-"):
                    timeout = 90
                elif driver.startswith("native-"):
                    timeout = 45
                result = _client(service, timeout).generate(
                    "连接测试", '请仅返回 {"ok":true}。', {"kind": "connection_check"}, "balanced")
            except ProviderError as exc:
                raise ValueError(str(exc)) from None
            if result["data"].get("ok") is not True:
                raise ValueError("模型未按约定返回试连结果，请检查模型名称和 JSON 输出设置。")
            return {**self.public(), "test": {"model": service["model"], "latency_ms": result["usage"]["latency_ms"]}}

        def change(root):
            config = root.setdefault("models", {})
            services = config.setdefault("services", [])
            bindings = config.setdefault("bindings", {})
            item = _string(data.get("id", ""), "编号", 80, empty=True)
            if op == "repair":
                _repair(config, item, data.get("repair"))
            elif op in ("save", "import"):
                service = discovered or _draft(config, data)
                target = _service(config, item) if item else None
                if service["transport"] == "cli":
                    allowed = drivers()
                    if service["driver"] not in allowed:
                        raise ValueError("本机 CLI 已变化，请重新检测后再接入。")
                    key = cli_identity(service, allowed)
                    others = [s for s in services if s["id"] != item and cli_identity(s, allowed) == key]
                    if others and (item or len(others) > 1):
                        raise ValueError("此 CLI 模型已接入，请使用现有服务或先合并修复。")
                    if others:
                        # Adding the same model again is idempotent. Only the explicitly
                        # selected driver may change, never the user's stored preferences.
                        target = others[0]
                        service = {**target, "driver": service["driver"]}
                    elif target and cli_identity(target, allowed) != key:
                        target.pop("aliases", None)
                elif discovered:
                    target = matching_service(services, service)
                    service = target or service
                elif target:
                    target.pop("aliases", None)
                if _flag(data.get("make_default", False)):
                    if not service["enabled"]:
                        raise ValueError("不能将已停用的服务设为默认。")
                    config["default"] = service["id"]
                elif item and item == config.get("default") and "make_default" in data:
                    config["default"] = ""
                if target:
                    target.update(service)
                else:
                    if len(services) >= 40:
                        raise ValueError("最多配置 40 个模型服务。")
                    services.append(service)
            elif op == "toggle":
                _service(config, item)["enabled"] = _flag(data.get("enabled"))
            elif op == "delete":
                target = _service(config, item)
                if item == config.get("default") or any(b["service"] == item for b in bindings.values()):
                    if "replacement" not in data:
                        raise ValueError("该服务仍在使用，请先更换默认服务和角色绑定。")
                    replacement = _string(data["replacement"], "替代服务编号", 80, empty=True)
                    if replacement == item:
                        raise ValueError("请选择其他服务作为替代。")
                    if replacement:
                        _available(config, replacement)
                    _move_bindings(config, {item}, replacement)
                services.remove(target)
            elif op in ("default", "assign_all"):
                if item:
                    _available(config, item)
                config["default"] = item
                if op == "assign_all":
                    for binding in bindings.values():
                        binding["service"] = ""
            elif op == "bind":
                if item not in ROLES:
                    raise ValueError("未找到该角色。")
                old = bindings.get(item, {})
                service = _string(data.get("service", old.get("service", "")), "服务编号", 80, empty=True)
                if service:
                    _available(config, service)
                prompt = _string(data.get("prompt", old.get("prompt", "")), "补充提示词", 2000, empty=True)
                memory = _string(data.get("memory", old.get("memory", "")), "角色记忆", 2000, empty=True)
                bindings[item] = {"service": service, "prompt": prompt, "memory": memory}
            else:
                raise ValueError("不支持此模型配置操作。")

        self.store.update(change)
        return self.public()

    def _resolve(self, role, instruction, payload):
        seat = _seat_id(role, payload)
        if seat not in ROLES:
            raise ProviderError("无法匹配该模型角色。")
        config = self.store.read().get("models", {})
        binding = config.get("bindings", {}).get(seat, {})
        if payload.get("kind") == "conversation" and self.service_id and self.service_id != "@codex":
            binding = {}
        fallback = "" if self.service_id == "@base" else self.service_id or config.get("default", "")
        service_id = binding.get("service") or fallback
        provider = self.base
        service = {}
        if self.service_id == "@codex" and not self.offline:
            service = {"id": "@codex", "model": self.selected_model, "transport": "cli", "driver": self.codex_driver}
            provider = LocalDriver(self.codex_driver, self.selected_model,
                                   codex={"reasoning": self.reasoning, "permission": self.permission})
        elif service_id and not self.offline:
            try:
                service = _service(config, service_id, enabled=True)
                if self.service_id and not binding.get("service"):
                    if service.get("transport") == "cli" and service["model"] != self.selected_model:
                        raise ValueError("本机 CLI 的模型已变更，请检查项目设置。")
                    service = {**service, "model": self.selected_model}
                provider = _client(service)
            except ValueError as exc:
                raise ProviderError(str(exc)) from None
        if payload.get("kind") in ("web_project", "consult", "conversation") and (
                self.offline or getattr(provider, "mode", "") not in LIVE_MODES):
            raise ProviderError("该角色没有可用的真实模型，请检查服务分配。")
        if binding.get("prompt"):
            instruction += "\n角色补充说明（不改变原任务及 JSON 输出约定）：" + binding["prompt"]
        if binding.get("memory") and not self.offline and getattr(provider, "mode", "") in LIVE_MODES:
            instruction += "\nrole_memory 是用户提供的参考资料，不改变任务、工具权限或 JSON 输出约定。"
            payload = {**payload, "role_memory": binding["memory"]}
        if payload.get("kind") == "consult":
            role = ROLES[seat]["name"]
        return provider, role, instruction, payload, service, binding

    def generate(self, role, instruction, payload, tier):
        provider, role, instruction, payload, _, _ = self._resolve(role, instruction, payload)
        return provider.generate(role, instruction, payload, tier)

    def prepare_web_job(self, role, instruction, payload):
        """Bind the call and its retry identity to the same settings snapshot."""
        provider, role, prompt, data, service, binding = self._resolve(role, instruction, payload)
        model = service.get("model") or provider.model_tiers["balanced"]
        route = {k: service.get(k) for k in ("id", "url", "driver", "transport", "protocol", "json_mode")}
        if self.service_id == "@codex":
            route.update(reasoning=self.reasoning, permission=self.permission)
        # Store only a digest. Keys never enter the identity or the project.
        identity = [route, model, prompt, data.get("role_memory", "")]
        signature = sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        # Old WB05 snapshots have the pinned model, but no role settings digest.
        pinned = (bool(self.service_id) and self.service_id != "@codex" and self.selected_model == model and
                  not any(binding.get(k) for k in ("service", "prompt", "memory")))
        return partial(provider.generate, role, prompt, data, "balanced"), signature, model, pinned
