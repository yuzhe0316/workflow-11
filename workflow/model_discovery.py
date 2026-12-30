"""Read local model metadata. Never start CLIs, test credentials or call a remote API."""
from concurrent.futures import ThreadPoolExecutor, wait
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re

from .local_driver import drivers
from .native_agents import antigravity_home

try:
    import tomllib
except ImportError:  # Python 3.10, still supported by the workbench.
    tomllib = None


_LIMIT = 256 * 1024
_OFFICIAL = {
    "OpenAI": ("OPENAI_API_KEY", "https://api.openai.com/v1"),
    "DeepSeek": ("DEEPSEEK_API_KEY", "https://api.deepseek.com"),
}
_LOCAL = {
    "Ollama": (11434, "/api/tags", "models", "name"),
    "LM Studio": (1234, "/v1/models", "data", "id"),
}
_CLI = {"codex": "Codex", "claude": "Claude Code", "gemini": "Gemini CLI", "pi": "Pi", "antigravity": "Antigravity"}
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="model-discovery")


def _model(value):
    """Display only identifiers, never a path, URL, key or arbitrary config text."""
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:@/+-]{0,119}", value):
        return ""
    if ".." in value or ":/" in value or re.search(r"(?i)(^|[/@:])(sk-|gh[pousr]_|github_pat_|AIza)", value):
        return ""
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "HELIU_CLAUDE_API_KEY", "HELIU_GEMINI_API_KEY"):
        token = os.getenv(key, "").strip()
        if token and token in value:
            return ""
    return value


def _read_config(path):
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        return {}
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        with path.open("rb") as stream:
            raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            return {}
        text = raw.decode("utf-8-sig")
        if path.suffix == ".toml":
            if not tomllib:
                # Only simple top-level strings can be read safely without a TOML parser.
                header = re.split(r"(?m)^\s*\[", text, maxsplit=1)[0]
                return dict(re.findall(r'''(?m)^\s*(model|model_provider)\s*=\s*["']([\w./:+-]+)["']''', header))
            data = tomllib.loads(text)
        else:
            data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _candidate(kind, name, source, model, note, *, available=True, driver="", url=""):
    # Bind an import to the observed driver identity or endpoint AND the model shown.
    # Never hash or place key material into public IDs.
    identity = json.dumps([kind, name, source, model, url, driver], ensure_ascii=True).encode()
    return dict(id=kind + "-" + sha256(identity).hexdigest()[:24], name=name, source=source,
                kind=kind, model=model, url=url, driver=driver, note=note, available=available)


def _cli_candidates():
    found = {item["native"]: key for key, item in drivers().items() if item.get("native") in _CLI}
    home = Path.home()
    for agent, name in _CLI.items():
        driver = found.get(agent, "")
        if agent != "codex" and not driver:
            continue
        available = bool(driver)
        source = "本机 CLI"
        note = "未验证登录状态。调用时使用本机 CLI。"
        if agent == "codex":
            folder = Path(os.getenv("CODEX_HOME") or home / ".codex")
            config = _read_config(folder / "config.toml")
            profile = config.get("profile")
            profiles = config.get("profiles")
            if isinstance(profile, str) and isinstance(profiles, dict) and isinstance(profiles.get(profile), dict):
                config.update(profiles[profile])
            model = _model(config.get("model"))
            if not driver and not model:
                continue
            if model:
                source = "Codex · config.toml"
                note = "调用时显式指定此模型，沿用 Codex 登录。未验证模型权限。"
            if config.get("model_provider") not in (None, "", "openai"):
                available = False
                note = "检测到自定义提供商。只读适配器不加载该路由，请手动核对接口。"
            if not driver:
                note = "已发现模型设置，未找到可绑定的 Codex 命令。"
        elif agent == "pi":
            folder = Path(os.getenv("PI_CODING_AGENT_DIR") or home / ".pi/agent")
            model = _model(_read_config(folder / "settings.json").get("defaultModel"))
            if model:
                source = "Pi · settings.json"
        elif agent == "antigravity":
            settings = _read_config(antigravity_home() / "antigravity-cli" / "settings.json")
            model = _model(settings.get("model"))
            if model:
                source = "Antigravity · settings.json"
            note = "调用时沿用本机 Antigravity 登录。未验证登录状态与模型权限。"
        else:
            settings = _read_config(home / ("." + agent) / "settings.json")
            value = settings.get("model")
            model = _model(value.get("name") if isinstance(value, dict) else value)
            if model:
                source = name + " · settings.json"
            variable = f"HELIU_{agent.upper()}_API_KEY"
            available = bool(os.getenv(variable, "").strip())
            note = ("将使用专用环境变量，未试连。" if available else f"启动合流前需设置 {variable}。")
        yield _candidate("cli", name, source, model or "default", note, available=available, driver=driver)


def _env_candidates():
    for name, (variable, official) in _OFFICIAL.items():
        prefix = variable.removesuffix("_API_KEY")
        token = os.getenv(variable, "").strip()
        bases = [os.getenv(prefix + suffix, "").strip().rstrip("/") for suffix in ("_BASE_URL", "_API_BASE")]
        model = _model(os.getenv(prefix + "_MODEL"))
        if name == "DeepSeek":
            model = model or _model(os.getenv("DEEPSEEK_FAST_MODEL")) or "deepseek-flash"
        if not token and not any(bases):
            continue
        # Never copy an environment key to a custom, ambiguous or loopback URL.
        # Do not echo the original URL: paths, queries and userinfo may contain secrets.
        allowed = {official, official + "/chat/completions"}
        if name == "DeepSeek":
            allowed.update({official + "/v1", official + "/v1/chat/completions"})
        if any(base and base not in allowed for base in bases):
            yield _candidate("env", name, prefix + " 环境变量", model,
                             "自定义地址需手动添加，合流不会转发环境变量中的密钥。", available=False)
            continue
        valid = bool(token) and len(token) <= 4096 and all(33 <= ord(c) <= 126 for c in token)
        note = ("仅在接入时将密钥副本保存至本机，未试连。" if valid else f"请检查 {variable} 是否已配置。")
        if valid and not model:
            note = "请填写模型名称。" + note
        yield _candidate("env", name, variable, model, note, available=valid, url=official)


def _local_candidates(name):
    port, path, collection, field = _LOCAL[name]
    address = f"http://127.0.0.1:{port}"
    # Direct connection to a fixed loopback port. No proxies, redirects or Authorization.
    conn = HTTPConnection("127.0.0.1", port, timeout=0.55)
    try:
        conn.request("GET", path, headers={"Accept": "application/json", "Connection": "close"})
        with conn.getresponse() as response:
            if response.status != 200:
                return []
            raw = response.read(_LIMIT + 1)
            if len(raw) > _LIMIT:
                return []
        data = json.loads(raw)
    except (OSError, HTTPException, ValueError, RecursionError):
        return []
    finally:
        conn.close()
    if not isinstance(data, dict) or not isinstance(data.get(collection), list):
        return []
    models = dict.fromkeys(_model(item.get(field)) for item in data[collection] if isinstance(item, dict))
    models.pop("", None)
    source = f"本机端口 {port}"
    if not models:
        return [_candidate("local", name, source, "", "服务已响应，暂无可识别的模型。",
                           url=address + "/v1", available=False)]
    return [_candidate("local", name, source, model, "已读取本机模型清单，尚未测试对话能力。",
                       url=address + "/v1") for model in list(models)[:64]]


def _scan(kind=None):
    jobs = [_POOL.submit(_local_candidates, name) for name in _LOCAL] if kind in (None, "local") else []
    if kind in (None, "cli"):
        yield from _cli_candidates()
    if kind in (None, "env"):
        yield from _env_candidates()
    if jobs:
        completed, pending = wait(jobs, timeout=0.8)
        for job in pending:
            job.cancel()
        for job in jobs:
            if job in completed:
                yield from job.result()


def _native_agent(driver):
    match = re.fullmatch(r"native-([a-z]+)-[0-9a-f]{16}", driver or "")
    return match.group(1) if match else ""


def matching_service(services, candidate):
    def identity(row):
        endpoint = row.get("url", "").rstrip("/").removesuffix("/chat/completions")
        driver = row.get("driver", "")
        return driver, "" if driver else row.get("protocol", "openai"), endpoint, row["model"]
    key = identity(candidate)
    return next((row for row in services if identity(row) == key), None)


def cli_identity(service, allowed):
    """A native upgrade changes the fingerprint, not the provider/model pair.

    Only a currently registered native driver can be the repair destination.
    A custom adapter with a similar name is always separate.
    """
    if service.get("transport") != "cli":
        return None
    driver = service["driver"]
    agent = _native_agent(driver)
    if agent in _CLI and driver not in allowed:
        matches = [key for key, entry in allowed.items()
                   if entry.get("native") == agent and _native_agent(key) == agent]
        if len(matches) == 1:
            driver = matches[0]
    return driver, service["model"]


def discover_models(public=None):
    services = (public or {}).get("services", [])
    return {"items": [{**row, "registered": bool(matching_service(services, row))} for row in _scan()]}


def import_fields(request):
    if set(request) - {"action", "candidate", "model", "make_default"}:
        raise ValueError("自动接入只接受候选编号、模型名称与默认服务选项。")
    selected = request.get("candidate")
    if not isinstance(selected, str) or not re.fullmatch(r"(cli|env|local)-[0-9a-f]{24}", selected):
        raise ValueError("请选择检测到的模型。")
    item = next((row for row in _scan(selected.split("-")[0]) if row["id"] == selected), None)
    if not item or not item["available"]:
        raise ValueError("此候选已变化或暂不可用，请重新检测。")
    model = _model(request.get("model", item["model"]))
    if not model:
        raise ValueError("请填写有效的模型标识，不能包含密钥、空格或命令。")
    fields = {"name": item["name"], "model": model}
    if item["kind"] == "cli":
        return {**fields, "transport": "cli", "driver": item["driver"]}
    if item["kind"] == "env":
        key, url = _OFFICIAL[item["name"]]
        return {**fields, "url": url, "key": os.getenv(key, "")}
    return {**fields, "url": item["url"]}
