"""Detect native agent commands without executing them or reading credential files."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re


# Keep direct invocation narrower than discovery. Commands with no constrained
# stdin mode are terminal handoffs, never disguised as model providers.
_AGENTS = {
    "claude": ("Claude Code", ("claude",)),
    "codex": ("Codex", ("codex",)),
    "pi": ("Pi", ("pi",)),
    "opencode": ("OpenCode", ("opencode",)),
    "gemini": ("Gemini CLI", ("gemini",)),
    "cursor": ("Cursor", ("cursor-agent", "cursor")),
    "antigravity": ("Antigravity", ("agy",)),
    "kimi": ("Kimi Code CLI", ("kimi",)),
    "hermes": ("Hermes Agent", ("hermes",)),
}
_NPM = {
    "claude": "@anthropic-ai/claude-code/cli.js",
    "codex": "@openai/codex/bin/codex.js",
    "pi": "@mariozechner/pi-coding-agent/dist/cli.js",
    "gemini": "@google/gemini-cli/dist/index.js",
}
_NOTES = {
    "codex": "使用本机 Codex 登录，默认只读。项目可单独设置工程权限，调用可能计费。",
    "claude": "无工具打印模式。启动服务前需设置 HELIU_CLAUDE_API_KEY，调用可能计费。",
    "pi": "使用本机 Pi 登录，关闭工具、扩展及会话保存。请先试连，调用可能计费。",
    "gemini": "禁用工具与扩展。启动服务前需设置 HELIU_GEMINI_API_KEY，调用可能计费。",
    "antigravity": "使用本机 Antigravity 登录，关闭工具与斜杠命令。请先试连，调用可能消耗额度。",
}


def _store_codex():
    """Explorer does not inherit the extra PATH supplied inside Codex Desktop."""
    import winreg

    repository = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                  r"\CurrentVersion\AppModel\Repository\Packages")
    base = Path(os.environ["ProgramFiles"]) / "WindowsApps"
    versions = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, repository) as packages:
            for i in range(winreg.QueryInfoKey(packages)[0]):
                name = winreg.EnumKey(packages, i)
                match = re.fullmatch(r"OpenAI\.Codex_(\d+\.\d+\.\d+\.\d+)_(x64|arm64)__2p2nqsd0c76g0", name)
                if match:
                    versions.append((tuple(map(int, match[1].split("."))), name))
    except OSError:
        return []
    # Only derive paths beneath WindowsApps. Never run arbitrary registry values.
    return [base / name / "app/resources" for _, name in sorted(versions, reverse=True)]


def _roots():
    # Do not use shutil.which on Windows: it may prepend the current directory.
    home = Path.home()
    paths = [Path(s.strip('"')) for s in os.environ.get("PATH", "").split(os.pathsep) if s]
    paths.extend([home / ".local/bin", home / ".opencode/bin", home / ".hermes/venv/bin"])
    if os.name == "nt":
        appdata = home / "AppData"
        local = appdata / "Local"
        paths.extend([appdata / "Roaming/npm", local / "agy/bin",
                      local / "Programs/cursor/resources/app/bin", local / "Microsoft/WindowsApps",
                      home / ".hermes/venv/Scripts"])
        if os.environ.get("ProgramFiles"):
            paths.extend(_store_codex())
    return list(dict.fromkeys(p for p in paths if p.is_absolute() and not p.drive.startswith("\\")))


def _safe(path):
    try:
        if not path.is_file() or not os.access(path, os.X_OK):
            return None
        real = path.resolve(strict=True)
        if real.drive.startswith("\\") or (os.name == "nt" and real.suffix.lower() != ".exe"):
            return None
        if real.stem.lower() in {"cmd", "pwsh", "powershell", "wscript", "cscript", "sh", "bash"}:
            return None
        repo = Path(__file__).resolve().parents[1]
        if real.is_relative_to(repo) or real.is_relative_to(Path.cwd()):
            return None
        return real
    except (OSError, ValueError, RuntimeError):
        return None


def _candidates():
    targets = {name for _, names in _AGENTS.values() for name in names}
    if os.name == "nt":
        targets = {name + ext for name in targets for ext in (".cmd", ".exe")} | {"node.exe"}
    result = {target: [] for target in targets}
    for folder in _roots():
        # One directory read instead of hundreds of failed per-file lookups
        # on every settings refresh. Retain only the exact target names.
        try:
            with os.scandir(folder) as listing:
                for item in listing:
                    name = os.path.normcase(item.name)
                    if name in targets:
                        result[name].append(folder / item.name)
        except OSError:
            continue
    return result


def _command(agent, names, candidates):
    # npm .cmd/.ps1 launchers are never parsed or passed to a shell. Only use
    # the known npm package entrypoint next to the shim with a native node.exe.
    for name in names:
        for exe in candidates[name + ".exe" if os.name == "nt" else name]:
            real = _safe(exe)
            if real:
                return exe.name, [str(real)]
    if os.name == "nt":
        for name in names:
            for shim in candidates[name + ".cmd"]:
                if not shim.is_file():
                    continue
                if agent in _NPM:
                    root = shim.parent
                    entry = root / "node_modules" / _NPM[agent]
                    allowed = (entry.is_file() and entry.resolve().is_relative_to(root.resolve())
                               and not entry.resolve().is_relative_to(Path.cwd())
                               and not entry.resolve().is_relative_to(Path(__file__).resolve().parents[1]))
                    if allowed:
                        for executable in candidates["node.exe"]:
                            node = _safe(executable)
                            if node:
                                return shim.name, [str(node), str(entry.resolve())]
                return shim.name, []
    return "", []


def _identity(agent, argv):
    # Replacing or moving a program invalidates existing bindings instead of
    # silently routing an already configured role to a different binary.
    digest = sha256()
    for part in argv:
        stat = Path(part).stat()
        digest.update(repr((part, stat.st_ino, stat.st_size, stat.st_mtime_ns)).encode())
    return f"native-{agent}-{digest.hexdigest()[:16]}"


def _scan():
    candidates = _candidates()
    for agent, (name, aliases) in _AGENTS.items():
        try:
            executable, argv = _command(agent, aliases, candidates)
            driver = _identity(agent, argv) if argv and agent in _NOTES else ""
        except (OSError, ValueError, RuntimeError):
            executable, argv, driver = "", [], ""
        if not executable:
            note = "未找到本机命令。安装后刷新，PATH 变更后请重启工作台。"
        elif driver:
            note = _NOTES[agent]
        elif agent == "cursor" and executable.lower() in ("cursor", "cursor.exe", "cursor.cmd"):
            note = "检测到 Cursor 编辑器入口。请在编辑器中使用，不作为命令行模型。"
        elif not argv:
            note = "发现批处理入口，未找到受支持的直接启动方式。请使用终端。"
        else:
            note = "可在终端手动使用。自动调用需要另行登记支持 JSON 的适配器。"
        public = dict(detected=bool(executable), executable=executable, driver=driver, note=note)
        yield agent, public, {"native": agent, "name": f"{name} · 本机 CLI", "argv": argv}


def discover():
    """Return UI-safe metadata only. Discovery makes no network/model calls."""
    return {agent: public for agent, public, _ in _scan()}


def native_drivers():
    return {info["driver"]: entry for _, info, entry in _scan() if info["driver"]}


CODEX_EFFORTS = ("low", "medium", "high", "xhigh", "ultra")
CODEX_SANDBOX = {"structured": "read-only", "project": "workspace-write", "full": "danger-full-access"}


def codex_catalog(allowed):
    """Only expose selectable identifiers, never account data, instructions or paths."""
    available = any(entry.get("native") == "codex" for entry in allowed.values())
    profile = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    efforts = {}
    try:
        with (profile / "models_cache.json").open("rb") as src:
            raw = src.read(4_194_305)
        rows = json.loads(raw)["models"] if len(raw) <= 4_194_304 else []
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        rows = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("visibility") != "list" or row.get("supported_in_api") is False:
            continue
        slug = row.get("slug")
        if not isinstance(slug, str) or not re.fullmatch(r"(?:gpt-|codex-|o[1-9])[a-z0-9._-]{0,110}", slug):
            continue
        levels = row.get("supported_reasoning_levels")
        levels = [item.get("effort") for item in levels if isinstance(item, dict)] if isinstance(levels, list) else []
        efforts[slug] = [level for level in CODEX_EFFORTS if level in levels]
    return {"available": available, "models": list(efforts) or ["default"], "efforts": efforts or {"default": []}}


def validate_model(driver, model):
    if re.fullmatch(r"native-[a-z]+-[0-9a-f]{16}", driver) and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,119}", model):
        raise ValueError("原生 CLI 模型请填 default 或模型标识，不能包含空格、选项或命令。")


def antigravity_home():
    """Parent of antigravity-cli, resolved before the child gets its temporary home."""
    return Path.home() / ".gemini"


def _windows_proxy(*hosts):
    # Older CLI transports may only check HTTPS_PROXY. Pass a local Windows
    # proxy only for services that use it. Never inherit credentials or remote URLs.
    if os.name != "nt":
        return {}
    from urllib import request
    from urllib.parse import urlsplit

    try:
        raw = request.getproxies_registry().get("https", "")
        if not raw or any(request.proxy_bypass_registry(host) for host in hosts):
            return {}
        proxy = urlsplit(raw)
        if (proxy.scheme != "http" or proxy.hostname not in ("127.0.0.1", "localhost", "::1")
                or not proxy.port or proxy.username is not None or proxy.password is not None
                or proxy.query or proxy.fragment or proxy.path not in ("", "/")):
            return {}
        host = "[::1]" if proxy.hostname == "::1" else proxy.hostname
        return {"HTTPS_PROXY": f"http://{host}:{proxy.port}", "NO_PROXY": "localhost,127.0.0.1,::1"}
    except (OSError, ValueError, AttributeError, re.error):
        return {}


def _codex_proxy():
    return _windows_proxy("chatgpt.com")


def prepare(agent, model, folder, *, reasoning="", permission="structured"):
    """Prepare arguments and minimal per-agent env for an explicit generation."""
    from .provider import ProviderError

    args = [] if model == "default" else ["--model", model]
    if agent == "codex":
        if permission not in CODEX_SANDBOX or reasoning not in ("", *CODEX_EFFORTS):
            raise ProviderError("无效的 Codex 推理强度或项目权限。")
        profile = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
        # Explorer launches with Windows Internet Settings, often without proxy
        # environment variables. Let Codex resolve each destination itself.
        network = ["-c", "features.respect_system_proxy=true"] if os.name == "nt" else []
        tools = ["--disable", "shell_tool"] if permission == "structured" else []
        effort = ["-c", f'model_reasoning_effort="{reasoning}"'] if reasoning else []
        return [*tools, "-c", "agents.enabled=false", *network, *effort, "exec", "--ignore-user-config",
                "--ephemeral", "--sandbox", CODEX_SANDBOX[permission], "--skip-git-repo-check", *args, "-"], {
                    "CODEX_HOME": profile, **_codex_proxy()}
    if agent == "pi":
        profile = os.environ.get("PI_CODING_AGENT_DIR") or str(Path.home() / ".pi/agent")
        return ["--no-tools", "--no-extensions", "--no-session", "--no-context-files",
                *args, "-p"], {"PI_CODING_AGENT_DIR": profile}
    if agent == "antigravity":
        # agy 1.6.4 on Windows resolves the cached login via USERPROFILE even
        # when GEMINI_HOME is set. Keep cwd, temp, app data and other CLIs isolated.
        profile_key = "USERPROFILE" if os.name == "nt" else "HOME"
        env = {
            profile_key: str(antigravity_home().parent),
            "AGY_CLI_NONINTERACTIVE_HEADLESS": "1",
            "AGY_CLI_DISABLE_AUTO_UPDATE": "1",
            **_windows_proxy("oauth2.googleapis.com", "cloudcode-pa.googleapis.com",
                             "daily-cloudcode-pa.googleapis.com", "aicode.googleapis.com",
                             "businessaicode.googleapis.com"),
        }
        settings = Path(folder) / "agy-settings.json"
        settings.write_text(json.dumps({
            "agentMode": "",
            "toolPermission": "strict",
            "disableSlashCommands": True,
            "permissions": {
                "deny": ["command(*)", "unsandboxed(*)", "read_file(*)",
                         "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]
            },
        }), encoding="utf-8")
        # A prompt passed to --print supersedes stdin. Keep the task off argv.
        return ["--no-server", "--disable-slash-commands", "--settings", str(settings),
                "--input-format", "text", "--output-format", "json", *args], env
    if agent not in ("claude", "gemini"):
        raise ProviderError("此 CLI 仅支持在终端中手动使用。")
    setting = f"HELIU_{agent.upper()}_API_KEY"
    token = os.environ.get(setting, "").strip()
    if not token:
        raise ProviderError(f"缺少本机环境变量 {setting}，请在启动工作台前配置。")
    if agent == "claude":
        return ["--bare", "--strict-mcp-config", "--disable-slash-commands", "--tools", "",
                "--no-session-persistence", *args, "--print"], {"ANTHROPIC_API_KEY": token}
    policy = Path(folder) / "deny-tools.toml"
    policy.write_text('[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n', encoding="utf-8")
    return ["--admin-policy", str(policy), "--extensions", "none", *args,
            "--prompt", "Follow the JSON instructions on standard input."], {"GEMINI_API_KEY": token}
