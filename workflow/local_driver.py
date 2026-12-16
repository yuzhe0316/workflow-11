"""One-shot, operator-approved CLI drivers for the structured model interface."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
import time

from .provider import MAX_INPUT_BYTES, MAX_RESPONSE_BYTES, OUTPUT_EXAMPLES, ProviderError, _json_object
from .native_agents import native_drivers, prepare, validate_model


DRIVER_FILE = Path.home() / ".dsh" / "workflow-11-drivers.json"
_SLOTS = threading.BoundedSemaphore(4)
_DENIED = {
    "cmd", "powershell", "pwsh", "wscript", "cscript", "mshta", "sh", "bash", "zsh", "dash",
    "fish", "ksh", "wsl", "git", "npx", "npm", "pnpm", "pip", "pip3", "uv", "uvx", "env",
}


def drivers():
    """Re-check the local allowlist on each use. Never return argv to an HTTP caller."""
    try:
        with DRIVER_FILE.open("rb") as f:
            raw = f.read(65537)
        entries = json.loads(raw.decode("utf-8-sig")) if len(raw) <= 65536 else None
    except FileNotFoundError:
        entries = []
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(entries, list):
        return {}
    result = native_drivers()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key, name, argv = entry.get("id"), entry.get("name"), entry.get("argv")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
            continue
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            continue
        if not isinstance(argv, list) or not 1 <= len(argv) <= 64:
            continue
        if not all(isinstance(a, str) and not any(ord(c) < 32 for c in a) for a in argv):
            continue
        exe = Path(argv[0])
        if not exe.is_absolute() or exe.drive.startswith("\\"):
            continue
        try:
            exe = exe.resolve(strict=True)
            if exe.drive.startswith("\\") or (os.name == "nt" and exe.suffix.lower() != ".exe"):
                continue
            if exe.stem.lower() in _DENIED or not exe.is_file() or not os.access(exe, os.X_OK):
                continue
        except (OSError, ValueError, RuntimeError):
            continue
        if key not in result:
            result[key] = {"name": name.strip(), "argv": [str(exe), *argv[1:]]}
    return result


def _environment(folder, executable):
    env = {k: v for k, v in os.environ.items() if k.lower() in {"windir", "systemroot"}}
    # No inherited API tokens, proxy settings, shell profile, repository or Git environment.
    env.update({name: folder for name in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR",
                                        "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")})
    env.update(PATH=str(Path(executable).parent) + os.pathsep + os.defpath, LANG="C.UTF-8",
               PYTHONIOENCODING="utf-8", GIT_CEILING_DIRECTORIES=folder, GIT_TERMINAL_PROMPT="0")
    return env


def _cleanup_group(process):
    """Return a release hook so both the command and lingering subprocesses are stopped."""
    if os.name != "nt":
        def stop():
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return stop
    import ctypes
    from ctypes.wintypes import HANDLE

    kernel = ctypes.windll.kernel32
    kernel.CreateJobObjectW.restype = HANDLE
    job = HANDLE(kernel.CreateJobObjectW(None, None))
    if not job or not kernel.AssignProcessToJobObject(job, HANDLE(int(process._handle))):
        if job:
            kernel.CloseHandle(job)
        process.kill()
        raise ProviderError("系统无法管理本机适配器进程。")

    def stop():
        kernel.TerminateJobObject(job, 1)
        kernel.CloseHandle(job)
    return stop


# Codex stderr may echo the prompt, credentials, and machine paths. Drain it
# continuously and retain only known failure categories, never the raw text.
_CODEX_FAILURES = (
    ((b"401 unauthorized", b"not logged in", b"refresh token", b"authentication failed",
      b"please run codex login", b"please sign in again"),
     "Codex 登录已失效。请在 Codex 中重新登录，然后重试。"),
    ((b"model_not_found", b"unsupported_model", b"model is not supported", b"model is not available",
      b"model is not currently supported", b"not supported when using codex"),
     "当前 Codex 账号无法使用此模型。请在「编辑」中核对模型名称或权限。"),
    ((b"429 too many requests", b"rate_limit_exceeded", b"usage limit", b"insufficient_quota"),
     "Codex 请求受限或额度不足。请查看账号用量，稍后重试。"),
    ((b"403 forbidden", b"access denied"),
     "Codex 拒绝了请求。请检查账号权限和网络访问设置。"),
    ((b"certificate verify failed", b"invalid peer certificate", b"unknownissuer", b"certificate error"),
     "Codex 无法验证服务器证书。请检查系统时间、证书与代理设置。"),
    ((b"error sending request", b"failed to connect", b"connection refused", b"connection reset",
      b"proxy error", b"tunnel error", b"stream disconnected", b"reconnecting...", b"dns error"),
     "Codex 网络连接中断。请检查网络和系统代理是否可用。"),
    ((b"unexpected argument", b"unrecognized option", b"unknown feature"),
     "Codex CLI 不支持当前参数。请更新后重新检测本机服务。"),
)


def _codex_diagnostics(stream, matches):
    tail = b""
    while chunk := stream.read1(4096):
        buf = tail + chunk.lower()
        for index, (markers, _) in enumerate(_CODEX_FAILURES):
            if any(marker in buf for marker in markers):
                matches.add(index)
        tail = buf[-64:]


def _invoke(argv, content, timeout, *, native=None, model=None):
    # A preloaded input file avoids blocking on a command that never reads stdin.
    with tempfile.TemporaryDirectory(prefix="heliu-cli-") as folder, tempfile.TemporaryFile(dir=folder) as stdin:
        stdin.write(content)
        stdin.seek(0)
        opts = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        env = _environment(folder, argv[0])
        private = []
        if native:
            args, options = prepare(native, model, folder)
            argv = [*argv, *args]
            env.update(options)
            private = [v.encode() for k, v in options.items() if k.endswith("_API_KEY")]
        diagnostics = set()
        stderr = subprocess.PIPE if native == "codex" else subprocess.DEVNULL
        with subprocess.Popen(argv, cwd=folder, env=env, shell=False,
                              stdin=stdin, stdout=subprocess.PIPE, stderr=stderr, **opts) as child:
            stop = _cleanup_group(child)
            reader = None
            if child.stderr is not None:
                reader = threading.Thread(target=_codex_diagnostics, args=(child.stderr, diagnostics), daemon=True)
                reader.start()
            timed_out = threading.Event()

            def expire():
                timed_out.set()
                stop()

            timer = threading.Timer(timeout, expire)
            timer.start()
            try:
                output = child.stdout.read(MAX_RESPONSE_BYTES + 1)
                if len(output) > MAX_RESPONSE_BYTES:
                    raise ProviderError("本机适配器输出过大，已停止本次调用。")
                code = child.wait()
            finally:
                timer.cancel()
                timer.join()
                if not timed_out.is_set():
                    stop()
                if reader:
                    reader.join(timeout=1)
            if native == "codex" and (timed_out.is_set() or code):
                if timed_out.is_set():
                    reason = (_CODEX_FAILURES[min(diagnostics)][1] if diagnostics else
                              "请检查系统代理和 Codex 登录状态后重试。")
                    raise ProviderError(f"Codex 在 {timeout:g} 秒内未完成请求，已超时。{reason}")
                if diagnostics:
                    raise ProviderError(_CODEX_FAILURES[min(diagnostics)][1])
                raise ProviderError("Codex CLI 未正常退出。请检查本机登录状态和模型设置。")
            if timed_out.is_set():
                raise ProviderError("本机适配器执行超时。")
            if code:
                raise ProviderError("本机适配器未正常退出，请在本机检查配置。")
            if any(token in output for token in private):
                raise ProviderError("输出包含凭据，已丢弃。")
            return output


def _check_output(value):
    if isinstance(value, dict):
        value.pop("reasoning_content", None)
        for key, item in value.items():
            if key.lower().replace("-", "_") in {
                "secret", "password", "api_key", "apikey", "access_token", "refresh_token", "authorization",
            }:
                raise ValueError
            _check_output(item)
    elif isinstance(value, list):
        for item in value:
            _check_output(item)


def _answer(raw, *, native=False):
    text = raw.decode("utf-8-sig").strip()
    if native and text.startswith(("```json\n", "```\n")) and text.endswith("```"):
        text = text.split("\n", 1)[1][:-3].strip()
    try:
        result = _json_object(text)
    except ValueError:
        if native:
            raise
        # Some CLIs print progress before a final single-line JSON document.
        result = _json_object(text.rsplit("\n", 1)[-1])
    if "data" in result and set(result) <= {"data", "model", "usage"}:
        result = result["data"]
    if not isinstance(result, dict):
        raise ValueError
    _check_output(result)
    if not result or result.get("error"):
        raise ValueError
    json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
    return result


class LocalDriver:
    mode = "compatible"

    def __init__(self, driver, model, timeout=45):
        self.driver = driver
        self.model_tiers = dict.fromkeys(("economy", "balanced", "strong"), model)
        self.timeout = timeout

    def generate(self, role, instruction, payload, tier):
        allowed = drivers().get(self.driver)
        if not allowed:
            raise ProviderError("本机适配器未获授权或不可用，请检查本机白名单。")
        model = self.model_tiers["balanced"]
        task = {"role": role, "instruction": instruction + "\n仅返回任务要求的 JSON 对象，不调用工具或修改文件。",
                "payload": payload, "tier": tier, "model": model}
        example = OUTPUT_EXAMPLES.get(payload.get("kind"))
        if example:
            task["example"] = example
        project = payload.get("kind") == "web_project"
        content = (json.dumps(task, ensure_ascii=False, allow_nan=False) + "\n").encode()
        if len(content) > (128000 if project else MAX_INPUT_BYTES):
            raise ProviderError("本机适配器输入过大，请缩短任务。")
        if not _SLOTS.acquire(timeout=3):
            raise ProviderError("本机适配器已达到并发上限，请稍后重试。")
        started = time.monotonic()
        try:
            native = allowed.get("native")
            if native:
                validate_model(self.driver, model)
            raw = _invoke(allowed["argv"], content, 150 if project else self.timeout, native=native, model=model)
            data = _answer(raw, native=bool(native))
        except (OSError, subprocess.SubprocessError):
            raise ProviderError("无法执行本机适配器，请检查程序和本机权限。") from None
        except (ValueError, TypeError, RecursionError):
            raise ProviderError("本机适配器未返回有效任务 JSON。") from None
        finally:
            _SLOTS.release()
        return {"data": data, "model": model, "usage": {
            "source": "local_cli", "latency_ms": round((time.monotonic() - started) * 1000),
            "billed": None, "estimated_cost_usd": None,
        }}
