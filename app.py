"""Serve the local Multi-Agent SE workbench and its same-origin JSON API."""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from workflow.engine import AUTOMATION_ACTIONS, WorkflowEngine, WorkflowError
from workflow.provider import DeepSeekProvider, DemoProvider
from workflow.store import RunStore, ServiceAlreadyRunning, service_lease

ROOT = Path(__file__).resolve().parent
MAX_BODY = 24_576
MAX_BACKGROUND_RUNS = 2
LOGGER = logging.getLogger(__name__)

# 契约 §4：本地单机默认以主持人身份操作；请求可用 actor 字段或 X-Actor 头声明身份。
# 字符串形式由 workflow.permissions.normalize_actor() 归一成完整 Actor；
# 模块未就绪时（RULE 尚未交付）字符串原样透传，不会因此 500。
DEFAULT_ACTOR = "host"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, engine, provider_name, model_tiers):
        self.engine = engine
        self.info = {"provider": provider_name, "model_tiers": model_tiers}
        # 整合自团队版：后台连续推进需要任务槽与工作线程。
        self._jobs_lock = Lock()
        self._jobs = {}
        self._closing = False
        self._workers = ThreadPoolExecutor(max_workers=MAX_BACKGROUND_RUNS,
                                           thread_name_prefix="workflow")
        super().__init__(("127.0.0.1", port), WorkbenchHandler)

    def submit_automation(self, run_id, action, version, command_id):
        """把 run_auto / run_guided / resume_automation 交给后台线程跑。"""
        with self._jobs_lock:
            if self._closing:
                raise ApiError(503, "service_closing", "工作台正在关闭。")
            if self.engine.command_recorded(run_id, command_id, action):
                return self.engine.get_run(run_id)
            if run_id in self._jobs:
                snapshot = self.engine.get_run(run_id)
                if snapshot.get("automatic_active"):
                    raise ApiError(409, "automation_active", "此运行已在后台推进。")
                self._jobs.pop(run_id)
            if len(self._jobs) >= MAX_BACKGROUND_RUNS:
                raise ApiError(429, "worker_capacity",
                               "已有两个运行正在推进，暂停其中一个或稍后再试。")
            snapshot, scheduled = self.engine.start_automation(run_id, action, version, command_id)
            if scheduled:
                epoch = snapshot["automation_started_version"]
                self._jobs[run_id] = epoch
                self._workers.submit(self._execute_automation, run_id, epoch)
            return snapshot

    def _execute_automation(self, run_id, epoch):
        try:
            self.engine.execute_automation(run_id, epoch)
        except Exception as error:
            LOGGER.error("Unexpected background failure: %s", type(error).__name__)
        finally:
            with self._jobs_lock:
                if self._jobs.get(run_id) == epoch:
                    del self._jobs[run_id]

    def server_close(self):
        with self._jobs_lock:
            self._closing = True
            jobs = list(self._jobs.items())
        for run_id, epoch in jobs:
            try:
                self.engine.request_pause(run_id, epoch)
            except WorkflowError:
                pass  # 已经在停止点上了。
        self._workers.shutdown(wait=True)
        super().server_close()


class WorkbenchHandler(BaseHTTPRequestHandler):
    server: WorkbenchServer

    def log_message(self, _format, *_args):
        # The CLI logs startup and unexpected errors, never request payloads.
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method):
        try:
            self._verify_local_request(method)
            url = urlsplit(self.path)
            if url.path == "/api" or url.path.startswith("/api/"):
                status, response = self._route(method, url.path, parse_qs(url.query))
                self._json(status, response)
            elif method == "GET":
                self._static(url.path)
            else:
                raise ApiError(405, "method_not_allowed", "该路径只支持读取。")
        except (ApiError, WorkflowError) as error:
            self._json(error.status, {"error": {"code": error.code, "message": str(error)}})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error:
            LOGGER.error("Unexpected request failure: %s", type(error).__name__)
            self._json(500, {"error": {"code": "internal_error", "message": "处理失败，请重试或查看终端。"}})

    def _verify_local_request(self, method):
        port = self.server.server_port
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed_hosts.update({"127.0.0.1", "localhost"})
        host = self.headers.get("Host", "").lower()
        if host not in allowed_hosts:
            raise ApiError(403, "local_host_required", "请从本机地址打开工作台。")
        origin = self.headers.get("Origin")
        # 契约 §4：允许显式声明身份的请求来源仍是同源页面；其它来源只读。
        if method in ("POST", "DELETE") and origin and origin != f"http://{host}":
            raise ApiError(403, "origin_rejected", "此操作需要从工作台页面发起。")

    def _actor(self, data=None):
        """契约 §4：身份取自显式声明，缺省为本机主持人。"""
        raw = None
        if isinstance(data, dict):
            raw = data.get("actor")
        if raw is None:
            raw = self.headers.get("X-Actor")
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
        return DEFAULT_ACTOR

    def _route(self, method, path, query):
        engine = self.server.engine
        if method == "GET" and path == "/api/health":
            return 200, {"status": "ok", **self.server.info}
        if method == "GET" and path == "/api/info":
            return 200, self.server.info
        if path == "/api/settings/key":
            # 网页里填 DeepSeek 密钥：只返回状态，绝不回显密钥本身。
            from workflow import provider as provider_lib

            if method == "GET":
                return 200, provider_lib.key_status()
            data = self._read_body()
            key = data.get("key", "")
            if not isinstance(key, str):
                raise ApiError(400, "invalid_field", "密钥格式无效。")
            key = key.strip()
            if key and not all(33 <= ord(ch) <= 126 and not ch.isspace() for ch in key):
                raise ApiError(400, "invalid_key", "密钥只能包含可见 ASCII 字符，不能有空格。")
            provider_lib.save_key(key)
            if key:
                # 填完立刻切到真实模型，不用重启。
                self.server.engine.provider = provider_lib.DeepSeekProvider(api_key=key)
                self.server.info = {"provider": "deepseek", "model_tiers": provider_lib.DeepSeekProvider(api_key=key).model_tiers}
            else:
                self.server.engine.provider = provider_lib.DemoProvider()
                self.server.info = {"provider": "demo", "model_tiers": provider_lib.DemoProvider.model_tiers}
            LOGGER.info("provider switched to %s", self.server.info["provider"])
            return 200, {**provider_lib.key_status(), "provider": self.server.info["provider"]}
        if method == "GET" and path == "/api/workflows":
            # 作业三「可定制」：前端用它渲染流程选择器。
            from workflow import workflows

            return 200, workflows.catalog()
        if method == "GET" and path == "/api/actors":
            # 契约 §4：身份与席位目录，供界面切换身份演示越权拒绝。
            try:
                from workflow.permissions import describe_actors
            except ImportError:
                return 200, {"actors": [], "default": DEFAULT_ACTOR}
            return 200, {"actors": describe_actors(), "default": DEFAULT_ACTOR}
        if path == "/api/runs":
            if method == "GET":
                return 200, {"runs": engine.list_runs()}
            data = self._read_body()
            # 整合团队版的 assisted 模式：交给 AI 提需求时可以不填规格，
            # 由引擎生成一个探索性议题。
            input_mode = self._text(data, "input_mode", 20) or "own"
            idea = self._text(data, "idea", 5000, required=(input_mode != "assisted"))
            title = self._text(data, "title", 120) or (idea[:32] if idea else "AI 代提需求")
            template = self._text(data, "template", 40) or None
            payload = {"title": title, "idea": idea, "template_id": template,
                       "input_mode": input_mode}
            return 201, engine.create_run(**self._supported(engine.create_run, payload))

        parts = path.strip("/").split("/")
        if len(parts) < 3 or parts[:2] != ["api", "runs"]:
            raise ApiError(404, "not_found", "找不到该接口。")
        run_id = parts[2]
        if not run_id or len(run_id) > 100:
            raise ApiError(404, "not_found", "找不到该运行。")
        if method == "GET" and len(parts) == 3:
            return 200, engine.get_run(run_id)
        if method == "DELETE" and len(parts) == 3:
            return 200, engine.delete_run(run_id)
        if method == "GET" and len(parts) == 4 and parts[3] == "report.docx":
            # 团队版能力：从一份运行快照生成只读 Word 报告。
            from workflow.report import word_report

            sequence = self._query_int(query, "seq", minimum=1) if "seq" in query else None
            return 200, word_report(engine.get_run(run_id, at=sequence))
        if method == "GET" and len(parts) == 4 and parts[3] == "implementation":
            # 简洁版实施报告：给看结果的人，不是给看流程的人。
            from workflow.implementation_report import report_markdown

            snapshot = engine.get_run(run_id)
            return 200, {"markdown": report_markdown(snapshot),
                         "format": "markdown", "run_id": run_id}
        if method == "GET" and len(parts) == 4 and parts[3] in {"history", "replay"}:
            return 200, engine.get_run(run_id, at=self._query_int(query, "seq", minimum=1))
        if method == "GET" and len(parts) == 4 and parts[3] == "workflow":
            sequence = self._query_int(query, "seq", minimum=1) if "seq" in query else None
            snapshot = engine.get_run(run_id, at=sequence)
            tasks = snapshot.get("work_plan", [])
            if not tasks:
                raise ApiError(409, "plan_not_ready", "该版本尚未生成任务编排。")
            return 200, {
                "format_version": 1,
                "run_id": run_id,
                "run_version": snapshot["version"],
                "title": snapshot["title"],
                "tasks": tasks,
                "phases": snapshot["phases"],
            }
        if method == "GET" and len(parts) == 4 and parts[3] == "events":
            after = self._query_int(query, "after", minimum=0, default=0)
            snapshot = engine.get_run(run_id)
            return 200, {
                "version": snapshot["version"],
                "events": [event for event in snapshot["events"] if event["seq"] > after],
                "gaps": self._gaps(run_id),
            }
        if method == "GET" and len(parts) == 4 and parts[3] == "gaps":
            return 200, {"run_id": run_id, "gaps": self._gaps(run_id)}
        if method == "GET" and len(parts) == 4 and parts[3] == "evidence":
            return 200, self._require("evidence_index", run_id)
        if method == "GET" and len(parts) == 4 and parts[3] == "diff":
            source = self._query_int(query, "a", minimum=1)
            target = self._query_int(query, "b", minimum=1)
            return 200, self._require("diff", run_id, source, target)
        if method == "POST" and len(parts) == 4 and parts[3] == "branch":
            data = self._read_body()
            sequence = data.get("seq")
            if type(sequence) is not int or sequence < 1:
                raise ApiError(400, "invalid_seq", "请提供有效的分叉事件序号。")
            reason = self._text(data, "reason", 2000, required=True)
            return 201, self._require("branch", run_id, sequence, reason=reason)
        if method == "POST" and len(parts) == 4 and parts[3] == "actions":
            data = self._read_body()
            version = data.get("expected_version")
            if type(version) is not int or version < 0:
                raise ApiError(400, "invalid_version", "请提供当前版本号。")
            payload = {
                "action": self._text(data, "action", 40, required=True),
                "expected_version": version,
                "note": self._text(data, "note", 3000),
                "objection_id": self._text(data, "objection_id", 100) or None,
                "command_id": self._text(data, "command_id", 128) or None,
                "actor": self._actor(data),
                "scope": self._text(data, "scope", 20) or None,
                "scope_items": data.get("scope_items"),
                "candidate_id": self._text(data, "candidate_id", 120) or None,
                "requirement_edit": data.get("requirement_edit"),
            }
            action = payload["action"]
            # 整合自团队版：`background: true` 表示交给后台线程连续推进，返回 202。
            background = data.get("background", False)
            if type(background) is not bool or (background and action not in AUTOMATION_ACTIONS):
                raise ApiError(400, "invalid_background_action", "只有连续推进操作可以在后台执行。")
            if background:
                return 202, self.server.submit_automation(
                    run_id, action, version, payload["command_id"])
            # 自动推进过程中"本步之后停"：走引擎的暂停请求，而不是普通命令。
            if action == "pause_after_step":
                epoch = data.get("automation_version")
                if type(epoch) is not int or epoch < 1:
                    raise ApiError(400, "invalid_automation_version",
                                   "请提供本次后台执行的启动版本。")
                return 200, engine.request_pause(run_id, epoch)
            return 200, engine.command(run_id, **self._supported(engine.command, payload))
        raise ApiError(404, "not_found", "找不到该接口。")

    def _gaps(self, run_id):
        store = self.server.engine.store
        reader = getattr(store, "gaps", None)
        return reader(run_id) if callable(reader) else []

    @staticmethod
    def _supported(func, payload):
        """契约 §1：接口先定、模块后到。只传目标函数真的声明了的参数。"""
        import inspect

        try:
            signature = inspect.signature(func)
        except (TypeError, ValueError):
            return payload
        if any(param.kind is inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()):
            return payload
        return {key: value for key, value in payload.items() if key in signature.parameters}

    def _require(self, name, run_id, *args, **kwargs):
        """契约 §1/§6：接口先定，模块未就绪时明确报 501，不阻塞并行开发。

        只认 TRACE 模块导出的四个函数，**不从 engine/store 上按名字摸方法**：
        将来 engine 上出现同名方法会让 /evidence 静默返回错东西而不报错。
        """
        try:
            from workflow import replay
        except ImportError:
            raise ApiError(501, "not_implemented", f"接口 {name} 尚未接入（TRACE 模块）。") from None
        func = getattr(replay, name, None)
        if not callable(func):
            raise ApiError(501, "not_implemented", f"接口 {name} 尚未接入（TRACE 模块）。")
        store = getattr(self.server.engine, "store", None)
        engine = self.server.engine
        try:
            # 契约 §6 的 branch 需要 engine 才能开新运行；其余三个只用 store。
            if name == "branch":
                return func(store, engine, run_id, *args, **kwargs)
            return func(store, run_id, *args, **kwargs)
        except Exception as exc:
            from workflow.replay import ReplayUnavailable

            if isinstance(exc, ReplayUnavailable):
                raise ApiError(409, "replay_unavailable", str(exc)) from None
            raise

    def _read_body(self):
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "json_required", "请使用 JSON 提交请求。")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError as error:
            raise ApiError(400, "invalid_length", "请求长度无效。") from error
        if length < 1 or length > MAX_BODY:
            raise ApiError(413, "body_size", "请求内容为空或超出长度限制。")
        try:
            data = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError) as error:
            raise ApiError(400, "invalid_json", "请求内容不是有效的 JSON。") from error
        if not isinstance(data, dict):
            raise ApiError(400, "object_required", "请求需要 JSON 对象。")
        return data

    @staticmethod
    def _text(data, key, limit, required=False):
        value = data.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ApiError(400, "invalid_field", f"字段 {key} 格式无效或超出长度限制。")
        value = value.strip()
        if required and not value:
            raise ApiError(400, "missing_field", f"请填写 {key}。")
        return value

    @staticmethod
    def _query_int(query, key, minimum, default=None):
        values = query.get(key)
        if values is None and default is not None:
            return default
        try:
            if values is None or len(values) != 1:
                raise ValueError
            result = int(values[0])
            if not minimum <= result <= 2**31 - 1:
                raise ValueError
        except ValueError as error:
            raise ApiError(400, "invalid_query", f"参数 {key} 需要有效的整数。") from error
        return result

    def _static(self, path):
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            # app.js 是 ES module，第 1 行就 import 这个文件；漏了它整页白屏。
            "/insights.js": ("insights.js", "text/javascript; charset=utf-8"),
            "/mark.svg": ("mark.svg", "image/svg+xml"),
        }
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if path not in files:
            raise ApiError(404, "not_found", "找不到该页面。")
        name, content_type = files[path]
        try:
            content = (ROOT / "frontend" / name).read_bytes()
        except FileNotFoundError as error:
            raise ApiError(404, "asset_missing", "界面文件不存在。") from error
        self._send(200, content, content_type)

    def _json(self, status, response):
        # 二进制响应（例如团队版的 Word 报告）直接按字节发送，不走 JSON 序列化。
        if isinstance(response, (bytes, bytearray)):
            self._send(status, bytes(response),
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            return
        content = json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, content, "application/json; charset=utf-8")

    def _send(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if content:
            self.wfile.write(content)


def main():
    parser = argparse.ArgumentParser(description="启动第11组多智能体软件工程工作台。")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "workflow.sqlite3")
    # auto = 有已保存的密钥就用真实模型，没有就退回演示模式（不联网、不花钱）。
    parser.add_argument("--provider", choices=("auto", "demo", "deepseek"), default="auto")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with_key = args.provider == "deepseek"
    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if args.provider == "auto":
        # 网页里填过的密钥存在本机文件里，重启后应当继续生效。
        # 注意：只有这里（工作台启动）才读文件，make_provider() 保持纯函数。
        from workflow.provider import _read_saved_key

        if env_key or _read_saved_key():
            try:
                provider = DeepSeekProvider(allow_saved=True)
            except Exception as error:  # 密钥坏了也不该让工作台起不来
                print(f"密钥不可用（{error}），改用演示模式。", flush=True)
                provider = DemoProvider()
        else:
            provider = DemoProvider()
    elif with_key:
        if not env_key:
            from workflow.provider import _read_saved_key

            if not _read_saved_key():
                parser.error("DeepSeek 模式需要在当前进程环境中配置 DEEPSEEK_API_KEY，"
                             "或在工作台页面的「模型设置」里填写密钥。")
        provider = DeepSeekProvider(allow_saved=True)
    else:
        provider = DemoProvider()
    model_tiers = getattr(provider, "model_tiers", {})
    args.db.parent.mkdir(parents=True, exist_ok=True)
    # 数据库文件为 0 字节（被清理/中断留下）会让每次请求都 OperationalError。
    # 这种情况直接换一个可用文件名，而不是让整个工作台起不来。
    db_path = args.db
    if db_path.exists() and db_path.stat().st_size == 0:
        backup = db_path.with_name(f"{db_path.name}.empty-{int(time.time())}")
        try:
            db_path.replace(backup)
            print(f"检测到空数据库，已移到 {backup.name}，改为新建。", flush=True)
        except OSError:
            db_path = db_path.with_name(f"{db_path.stem}-{int(time.time())}{db_path.suffix}")
            print(f"空数据库无法移动，改用 {db_path.name}。", flush=True)
    engine = WorkflowEngine(RunStore(db_path), provider)
    # 界面上要显示的是"实际在用哪种模型"，不是启动参数名。
    provider_name = getattr(provider, "mode", "demo")
    with WorkbenchServer(args.port, engine, provider_name, model_tiers) as server:
        print(f"工作台 http://127.0.0.1:{server.server_port}  |  模型模式 {args.provider}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\\n工作台已关闭。")


if __name__ == "__main__":
    main()
