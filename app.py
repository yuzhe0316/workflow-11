"""Serve the local Multi-Agent SE workbench and its same-origin JSON API."""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit

from workflow.engine import AUTOMATION_ACTIONS, WorkflowEngine, WorkflowError
from workflow.kernel.errors import KernelError
from workflow.provider import DeepSeekProvider, DemoProvider, ProviderError
from workflow.workspace import Workspace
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


class FileDownload:
    """路由返回的三元响应：让 ZIP 等二进制内容按正确类型下载。"""

    def __init__(self, content: bytes, content_type: str, filename: str):
        self.content = content
        self.content_type = content_type
        self.filename = filename


class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt":
            # SO_REUSEADDR on Windows can send requests to an older instance,
            # whose desktop handshake belongs to another window.
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, port, engine, provider_name, model_tiers, *, offline=False):
        self.engine = engine
        self.workspace = Workspace(engine, offline=offline)
        self.info = {"provider": provider_name, "model_tiers": model_tiers}
        # 白盒流水线复用同一个 RunStore，但由独立引擎管理 10 节点状态。
        self._whitebox = None
        self._whitebox_lock = Lock()
        from workflow.showcase import Showcase
        self.showcase = Showcase()
        # 内核演示与作业三运行共享数据库文件，但使用独立的 kernel_* 表。
        self._kernel = None
        self._kernel_lock = Lock()
        # 整合自团队版：后台连续推进需要任务槽与工作线程。
        self._jobs_lock = Lock()
        self._jobs = {}
        self._closing = False
        self._workers = ThreadPoolExecutor(max_workers=MAX_BACKGROUND_RUNS,
                                           thread_name_prefix="workflow")
        super().__init__(("127.0.0.1", port), WorkbenchHandler)

    @property
    def kernel_service(self):
        """懒加载内核门面，避免未打开内核页时创建额外表。"""
        with self._kernel_lock:
            if self._kernel is None:
                from workflow.kernel.service import KernelService

                self._kernel = KernelService(self.engine.store.path)
            return self._kernel

    @property
    def whitebox(self):
        """懒加载白盒流水线引擎，旧流程不创建时零开销。"""
        with self._whitebox_lock:
            if self._whitebox is None:
                from workflow.whitebox import WhiteboxEngine

                instance = WhiteboxEngine(self.engine.store, provider=lambda: self.engine.provider)
                instance.recover_interrupted()
                self._whitebox = instance
            return self._whitebox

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
        self.showcase.close()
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
        except KernelError as error:
            self._json(error.status, {
                "error": {
                    "code": error.code,
                    "message": str(error),
                    "details": error.details,
                },
            })
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error:
            LOGGER.error("Unexpected request failure: %s", type(error).__name__)
            self._json(500, {"error": {"code": "internal_error", "message": "处理失败，请重试或查看终端。"}})

    def _verify_local_request(self, method):
        desktop_token = getattr(self.server, "desktop_token", None)
        if desktop_token and self.headers.get("X-Heliu-Desktop") != desktop_token:
            raise ApiError(403, "desktop_only", "请从合流桌面窗口访问。")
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

    def _workspace_paths(self):
        db_path = Path(self.server.engine.store.path).resolve()
        data_dir = db_path.parent
        portable_db = Path(os.environ.get("HELIU_PORTABLE_DB") or (ROOT / "Data" / "workflow.sqlite3"))
        user_db = Path(os.environ.get("HELIU_USER_DB") or default_database())
        choice_path = Path(os.environ.get("HELIU_WORKSPACE_CHOICE") or (user_db.parent.parent / "workspace-choice.json"))
        backup_root = data_dir / "backups"
        return db_path, data_dir, portable_db, user_db, choice_path, backup_root

    def _route(self, method, path, query):
        engine = self.server.engine
        if path.startswith('/api/showcase/'):
            case = self.server.showcase
            route = path.removeprefix('/api/showcase/')
            body = self._read_body() if method == 'POST' else {}
            if route == 'reset' and method == 'POST':
                if not isinstance(body.get('run'), str):
                    raise ApiError(400, 'missing_run', '请指定要预览的项目。')
                return case.start(self.server.whitebox, body['run'], body.get('sha256'))
            return case.request(method, route, self.headers, body)
        if path == "/api/kernel" or path.startswith("/api/kernel/"):
            return self._kernel_route(method, path, query)
        workspace = self.server.workspace
        if method == "GET" and path in ("/api/health", "/api/info"):
            from workflow import release_info, workspace_guard
            db_path, data_dir, portable_db, user_db, choice_path, _ = self._workspace_paths()
            ws_status = workspace_guard.resolve_workspace(portable_db, user_db, choice_path)
            ws_status["active_db"] = str(db_path)
            ws_status["data_dir"] = str(data_dir)
            info = {
                **self.server.info,
                "workspace": True,
                "offline": workspace.offline,
                "build": release_info.build_metadata(ROOT),
                "workspace_status": ws_status,
                "recovery": workspace_guard.read_crash_summary(data_dir),
            }
            try:
                info.update(provider="compatible" if workspace.hub.mode == "compatible" else self.server.info["provider"],
                            model_tiers=workspace.hub.model_tiers or self.server.info["model_tiers"],
                            custom_ready=workspace.hub.custom_ready)
            except (ValueError, ProviderError):
                info.update(provider="unavailable", custom_ready=False)
            return 200, ({"status": "ok", **info} if path == "/api/health" else info)
        if path == "/api/workspace/status" and method == "GET":
            from workflow import workspace_guard
            db_path, data_dir, portable_db, user_db, choice_path, _ = self._workspace_paths()
            status_obj = workspace_guard.resolve_workspace(portable_db, user_db, choice_path)
            status_obj["active_db"] = str(db_path)
            status_obj["data_dir"] = str(data_dir)
            return 200, status_obj
        if path == "/api/workspace/select" and method == "POST":
            from workflow import workspace_guard
            db_path, _, portable_db, user_db, choice_path, _ = self._workspace_paths()
            body = self._read_body()
            selected = self._text(body, "selected", 500, required=True)
            kind = self._text(body, "kind", 30) or "custom"
            target = Path(selected).resolve()
            allowed = {portable_db.resolve(), user_db.resolve(), db_path}
            if target not in allowed and not target.is_file():
                raise ApiError(400, "invalid_workspace", "所选工作区数据库不存在。")
            saved = workspace_guard.save_workspace_choice(choice_path, target, kind=kind)
            status_obj = workspace_guard.resolve_workspace(portable_db, user_db, choice_path)
            status_obj["active_db"] = str(db_path)
            status_obj["saved"] = saved
            status_obj["restart_required"] = str(target).lower() != str(db_path).lower()
            return 200, status_obj
        if path == "/api/workspace/backups" and method == "GET":
            from workflow import workspace_guard
            _, _, _, _, _, backup_root = self._workspace_paths()
            return 200, {"backups": workspace_guard.list_upgrade_backups(backup_root)}
        if path == "/api/workspace/backup" and method == "POST":
            from workflow import workspace_guard
            _, data_dir, _, _, _, backup_root = self._workspace_paths()
            body = self._read_body()
            label = self._text(body, "label", 60) or "upgrade"
            return 201, workspace_guard.create_upgrade_backup(data_dir, backup_root, label=label)
        if path == "/api/workspace/restore" and method == "POST":
            from workflow import workspace_guard
            _, data_dir, _, _, _, backup_root = self._workspace_paths()
            body = self._read_body()
            raw_dir = self._text(body, "backup_dir", 500, required=True)
            candidate = Path(raw_dir).resolve()
            try:
                candidate.relative_to(backup_root.resolve())
            except ValueError:
                raise ApiError(403, "invalid_backup_dir", "仅允许从本工作区备份目录中恢复。") from None
            try:
                return 200, workspace_guard.restore_upgrade_backup(candidate, data_dir)
            except (ValueError, RuntimeError, OSError) as exc:
                raise ApiError(400, "restore_failed", str(exc)) from None
        if path == "/api/workspace/recovery" and method == "GET":
            from workflow import workspace_guard
            _, data_dir, _, _, _, _ = self._workspace_paths()
            wb = self.server.whitebox
            pending_runs = []
            for item in wb.list_runs():
                pending_list = wb.ledger.pending_details(item["id"])
                if pending_list:
                    pending_runs.append({
                        "run_id": item["id"],
                        "title": item.get("title"),
                        "status": item.get("status"),
                        "node": item.get("node"),
                        "pending_request_ids": [p["id"] for p in pending_list],
                        "pending_requests": pending_list,
                    })
            return 200, {
                "last_crash": workspace_guard.read_crash_summary(data_dir),
                "pending_runs": pending_runs,
                "auto_redispatch": False,
            }
        if path == "/api/settings/discovery" and method == "GET":
            if self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none"):
                raise ApiError(403, "local_only", "请在合流工作台中检测本机服务。")
            from workflow.model_discovery import discover_models
            try:
                return 200, discover_models(workspace.hub.public())
            except ValueError as exc:
                raise ApiError(400, "discovery_error", str(exc)) from None
        if path == "/api/settings/agents" and method == "GET":
            from workflow.agent_access import catalog
            return 200, catalog()
        if path in ("/api/settings/models", "/api/settings/mcp", "/api/settings/preferences"):
            if method not in ("GET", "POST"):
                raise ApiError(405, "method_not_allowed", "只支持读取和提交配置。")
            payload = self._read_body() if method == "POST" else None
            try:
                result = workspace.settings(path.rsplit("/", 1)[1], payload)
                if path.endswith("/models") and isinstance(result.get("codex"), dict):
                    result["codex"]["desktop"] = bool(getattr(self.server, "desktop_token", None))
                return 200, result
            except ValueError as exc:
                raise ApiError(400, "settings_error", str(exc)) from None
        if path == "/api/settings/key":
            if method not in ("GET", "POST"):
                raise ApiError(405, "method_not_allowed", "不支持该配置操作。")
            # 网页里填 DeepSeek 密钥：只返回状态，绝不回显密钥本身。
            from workflow import provider as provider_lib

            if method == "GET":
                return 200, provider_lib.key_status()
            if workspace.offline:
                raise ApiError(400, "offline", "当前服务以演示模式启动，切换到自动模式可启用模型。")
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
                workspace.hub.base = provider_lib.DeepSeekProvider(api_key=key)
                self.server.info = {"provider": "deepseek", "model_tiers": provider_lib.DeepSeekProvider(api_key=key).model_tiers}
            else:
                workspace.hub.base = provider_lib.DemoProvider()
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
        if path == "/api/chat/document" and method == "POST":
            from workflow import chat_attachments
            try:
                return 200, chat_attachments.document(self._read_body(chat_attachments.MAX_BODY))
            except ValueError as exc:
                raise ApiError(400, "document_error", str(exc)) from None
        if path == "/api/chat":
            from workflow.conversation import converse, discard_chat, read_chat
            try:
                if method == "GET":
                    return 200, read_chat(engine.store, query.get("chat_id", [""])[0], query.get("project", [""])[0])
                if method == "DELETE":
                    return 200, discard_chat(engine.store, query.get("chat_id", [""])[0])
                if method == "POST":
                    from workflow import chat_attachments
                    return 200, converse(self.server.whitebox, self._read_body(chat_attachments.MAX_BODY),
                                         desktop=bool(getattr(self.server, "desktop_token", None)))
                raise ApiError(405, "method_not_allowed", "不支持该对话操作。")
            except (ValueError, ProviderError) as exc:
                raise ApiError(400, "conversation_error", str(exc)) from None
        if path == "/api/runs":
            if method == "GET":
                # 白盒运行与旧运行共用数据库，但列表里要带上 flow，避免旧引擎误读。
                legacy = [run for run in engine.list_runs()
                          if not str(run.get("id", "")).startswith("wb-")]
                summaries = legacy + self.server.whitebox.list_runs()
                summaries.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""),
                               reverse=True)
                return 200, {"runs": summaries}
            data = self._read_body()
            # 整合团队版的 assisted 模式：交给 AI 提需求时可以不填规格，
            # 由引擎生成一个探索性议题。
            input_mode = self._text(data, "input_mode", 20) or "own"
            idea = self._text(data, "idea", 5000, required=(input_mode != "assisted"))
            title = self._text(data, "title", 120) or (idea[:32] if idea else "AI 代提需求")
            template = self._text(data, "template", 40) or None
            flow = self._text(data, "flow", 20) or "legacy"
            if flow in ("whitebox", "wb", "whitebox-10"):
                review_policy = self._text(data, "review_policy", 20) or "auto"
                return 201, self.server.whitebox.create_run(
                    title=title, idea=idea, input_mode=input_mode,
                    review_policy=review_policy, source_id=self._text(data, "source_id", 60),
                    variant=self._text(data, "variant", 12) or "web",
                    request_limit=data.get("request_limit", 50),
                    revision=self._text(data, "revision", 1000),
                    service_id=self._text(data, "service_id", 80), model=self._text(data, "model", 120))
            if flow not in ("legacy", "classic", "six-stage"):
                raise ApiError(400, "invalid_flow", "未知的运行流程。")
            payload = {"title": title, "idea": idea, "template_id": template,
                       "input_mode": input_mode}
            return 201, engine.create_run(**self._supported(engine.create_run, payload))

        parts = path.strip("/").split("/")
        if len(parts) < 3 or parts[:2] != ["api", "runs"]:
            raise ApiError(404, "not_found", "找不到该接口。")
        run_id = parts[2]
        if not run_id or len(run_id) > 100:
            raise ApiError(404, "not_found", "找不到该运行。")
        if len(parts) == 4 and parts[3] in ("handoff", "handoff.zip", "terminal"):
            from workflow.agent_access import handoff
            operation = parts[3]
            if operation == "terminal":
                if method != "POST" or self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
                    raise ApiError(403, "local_only", "请在合流工作台内打开终端。")
                if self._read_body() != {"confirm": "new-snapshot"}:
                    raise ApiError(400, "invalid_action", "请确认创建独立任务目录。")
            elif method != "GET":
                raise ApiError(405, "method_not_allowed", "只支持读取交接包。")
            try:
                result = handoff(self.server, run_id, query, operation)
            except ValueError as exc:
                raise ApiError(400, "handoff_error", str(exc)) from None
            if operation == "handoff.zip":
                return 200, FileDownload(result, "application/zip", "heliu-handoff.zip")
            return 200, result
        if len(parts) == 4 and parts[3] in ("journal", "dossier.zip"):
            run = (self.server.whitebox if run_id.startswith("wb-") else engine).get_run(run_id)
            try:
                if method == "GET" and parts[3] == "dossier.zip":
                    return 200, FileDownload(workspace.journal.archive(run), "application/zip", "project-dossier.zip")
                if parts[3] == "journal":
                    if method == "GET":
                        return 200, workspace.project(run)
                    if method == "POST":
                        data = self._read_body()
                        if data.get("action") == "consult":
                            return 200, workspace.consult(run, data)
                        return 200, workspace.journal.action(run, data)
            except ValueError as exc:
                raise ApiError(400, "journal_error", str(exc)) from None
            raise ApiError(405, "method_not_allowed", "不支持该档案操作。")
        if run_id.startswith("wb-"):
            return self._whitebox_route(method, parts, run_id, query)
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

    # ------------------------------------------------------------ 白盒流水线接口

    def _whitebox_route(self, method, parts, run_id, query):
        engine = self.server.whitebox
        if len(parts) == 3:
            if method == "GET":
                run = engine.get_run(run_id)
                self.server.showcase.describe(run)
                return 200, run
            if method == "DELETE":
                return 200, engine.delete_run(run_id)
            raise ApiError(405, "method_not_allowed", "该白盒运行只支持读取或删除。")

        if len(parts) == 4:
            action = parts[3]
            if action == "versions":
                from workflow.whitebox import versions
                try:
                    if method == "GET":
                        return 200, versions.history(engine.store, run_id, query.get("base", [None])[0],
                                                      query.get("target", [None])[0])
                    if method == "POST":
                        return 200, versions.restore(engine, run_id, self._read_body())
                except ValueError as exc:
                    raise ApiError(409, "version_conflict", str(exc)) from None
            if method == "GET" and action == "events":
                after = self._query_int(query, "after", minimum=0, default=0)
                snapshot = engine.get_run(run_id)
                return 200, {
                    "version": snapshot["version"],
                    "events": [event for event in snapshot["events"] if event["seq"] > after],
                    "gaps": self._gaps(run_id),
                }
            if method == "GET" and action in ("history", "replay"):
                return 200, engine.get_run(
                    run_id, at=self._query_int(query, "seq", minimum=1))
            if method == "GET" and action == "workflow":
                snapshot = engine.get_run(run_id)
                return 200, {
                    "format_version": 1,
                    "run_id": run_id,
                    "run_version": snapshot["version"],
                    "flow": "whitebox",
                    "title": snapshot["title"],
                    "phases": snapshot["phases"],
                    "tasks": snapshot.get("work_plan") or [],
                }
            if method == "GET" and action == "implementation":
                return 200, {
                    "markdown": engine.report_markdown(run_id),
                    "format": "markdown",
                    "run_id": run_id,
                }
            if method == "GET" and action == "preview":
                content, filename = engine.preview_bytes(run_id)
                return 200, FileDownload(content, "application/zip", filename)
            if method == "GET" and action == "package":
                content, filename = engine.package_bytes(run_id)
                return 200, FileDownload(content, "application/zip", filename)
            if method == "GET" and action == "traceability":
                from workflow.whitebox import traceability_view
                snapshot = engine.get_run(run_id)
                live = snapshot.get("requirement_trace") or traceability_view.build_requirement_trace(snapshot)
                matrix = snapshot.get("traceability")
                if matrix:
                    live_by_id = {row["id"]: row for row in live.get("requirements") or []}
                    enriched_rows = []
                    for row in matrix.get("requirements") or []:
                        extra = live_by_id.get(row.get("id")) or {}
                        enriched_rows.append({
                            **row,
                            "chain": extra.get("chain"),
                            "missing_links": extra.get("missing_links", []),
                            "complete": extra.get("complete", True),
                        })
                    return 200, {
                        **matrix,
                        "requirements": enriched_rows,
                        "requirement_trace": live,
                        "coverage_audit": live.get("coverage_audit"),
                    }
                return 200, {
                    **live,
                    "requirement_trace": live,
                    "summary": {
                        **(live.get("summary") or {}),
                        "verified": (live.get("summary") or {}).get("complete", 0),
                    },
                }
            if method == "GET" and action == "receipt":
                snapshot = engine.get_run(run_id)
                checks = snapshot.get("checks") or []
                defects = snapshot.get("defects") or []
                events = snapshot.get("events") or []
                package = snapshot.get("package") or {}
                trace = snapshot.get("traceability") or {}
                return 200, {
                    "format_version": 1,
                    "run_id": run_id,
                    "flow": "whitebox",
                    "version": snapshot.get("version"),
                    "status": snapshot.get("status"),
                    "template": "whitebox-10",
                    "variant": snapshot.get("variant"),
                    "delivery_status": snapshot.get("delivery_status"),
                    "lineage": snapshot.get("lineage"),
                    "change_report": snapshot.get("change_report"),
                    "replan": snapshot.get("replan"),
                    "impact": snapshot.get("impact"),
                    "experience": snapshot.get("experience"),
                    "contracts": snapshot.get("contracts"),
                    "browser_evidence": snapshot.get("browser_evidence"),
                    "budget": snapshot.get("budget"),
                    "resolution": snapshot.get("resolution"),
                    "convergence": snapshot.get("convergence"),
                    "blocks": (snapshot.get("orchestration") or {}).get("blocks") or [],
                    "checks": {
                        "total": len(checks),
                        "passed": sum(1 for item in checks if item.get("passed")),
                    },
                    "defects": {
                        "total": len(defects),
                        "closed": sum(1 for item in defects if item.get("status") == "closed"),
                    },
                    "tests": snapshot.get("test_summary") or {},
                    "package": {
                        "filename": package.get("filename"),
                        "size": package.get("size"),
                        "sha256": package.get("sha256"),
                        "verified": package.get("verified"),
                        "cold_start": package.get("cold_start") or {},
                    },
                    "traceability": trace.get("summary") or {},
                    "events": {
                        "total": len(events),
                        "last_seq": events[-1].get("seq") if events else 0,
                    },
                }
            if method == "POST" and action == "actions":
                data = self._read_body()
                version = data.get("expected_version")
                if type(version) is not int or version < 0:
                    raise ApiError(400, "invalid_version", "请提供当前版本号。")
                action_name = self._text(data, "action", 40, required=True)
                return 200, engine.command(
                    run_id,
                    action=action_name,
                    limits=data.get("limits"),
                    confirm_full=bool(getattr(self.server, "desktop_token", None)) and data.get("confirm_full") is True,
                    expected_version=version,
                    note=self._text(data, "note", 3000),
                    command_id=self._text(data, "command_id", 128) or None,
                )
            raise ApiError(404, "not_found", "找不到该白盒接口。")

        if method == "GET" and len(parts) == 5 and parts[3] == "nodes":
            node_id = self._text({"node_id": parts[4]}, "node_id", 60, required=True)
            return 200, engine.node_detail(run_id, node_id)
        if method == "GET" and len(parts) == 5 and parts[3] == "artifacts":
            artifact_id = self._text({"artifact_id": parts[4]}, "artifact_id", 60, required=True)
            return 200, engine.artifact_detail(run_id, artifact_id)
        raise ApiError(404, "not_found", "找不到该白盒接口。")

    # ------------------------------------------------------------ 内核接口

    def _kernel_route(self, method, path, query):
        service = self.server.kernel_service
        if method == "GET" and path == "/api/kernel/info":
            return 200, service.info()
        if method in ("GET", "POST") and path == "/api/kernel/verify":
            return 200, service.verify()
        if method == "POST" and path == "/api/kernel/demo":
            data = self._read_body()
            mode = self._text(data, "mode", 20) or "enhanced"
            return 200, service.demo(mode=mode,
                                     max_steps=self._kernel_max_steps(data))
        if method == "POST" and path == "/api/kernel/discussion/demo":
            data = self._read_body()
            idea = self._text(data, "idea", 500) or None
            return 200, service.discussion_demo(idea)
        if path == "/api/kernel/runs":
            if method == "GET":
                return 200, service.list_runs()
            if method == "POST":
                data = self._read_body()
                title = self._text(data, "title", 120) or None
                mode = self._text(data, "mode", 20) or "enhanced"
                spec = data.get("spec")
                if spec is not None and not isinstance(spec, dict):
                    raise ApiError(400, "invalid_spec", "spec 必须是 JSON 对象。")
                run_id = self._text(data, "run_id", 80) or None
                return 201, service.create_run(
                    title, mode, spec, data.get("supplement"), run_id)
            raise ApiError(405, "method_not_allowed", "该路径只支持读取或创建运行。")

        parts = path.strip("/").split("/")
        if len(parts) < 4 or parts[:3] != ["api", "kernel", "runs"]:
            raise ApiError(404, "not_found", "找不到该内核接口。")
        run_id = parts[3]
        if not run_id or len(run_id) > 100:
            raise ApiError(404, "not_found", "找不到该内核运行。")
        if len(parts) == 4:
            if method == "GET":
                return 200, service.get_run(run_id)
            if method == "DELETE":
                return 200, service.delete_run(run_id)
            raise ApiError(405, "method_not_allowed", "该运行只支持读取或删除。")

        if len(parts) == 5:
            action = parts[4]
            if method == "GET" and action == "events":
                after = self._query_int(query, "after", minimum=0, default=0)
                return 200, service.events(run_id, after=after)
            if method == "GET" and action == "replay":
                return 200, service.replay(run_id)
            if method == "GET" and action == "calls":
                output_hash = (query.get("output_hash") or [""])[0]
                if output_hash and len(output_hash) > 128:
                    raise ApiError(400, "invalid_query", "output_hash 过长。")
                return 200, service.calls(run_id, output_hash or None)
            if method == "POST" and action == "step":
                return 200, service.step(run_id)
            if method == "POST" and action == "run":
                data = self._read_body()
                return 200, service.run_all(
                    run_id, max_steps=self._kernel_max_steps(data))
            if method == "POST" and action == "recover":
                data = self._read_body()
                task_id = self._text(data, "task_id", 64) or None
                return 200, service.recover(run_id, task_id)
            if method == "POST" and action == "messages":
                data = self._read_body()
                task_id = self._text(data, "task_id", 64, required=True)
                content = self._text(data, "content", 2000, required=True)
                role = self._text(data, "role", 40) or "host"
                return 202, service.queue_message(run_id, task_id, content, role)
        raise ApiError(404, "not_found", "找不到该内核接口。")

    @staticmethod
    def _kernel_max_steps(data):
        value = data.get("max_steps", 200)
        if type(value) is not int or not 1 <= value <= 500:
            raise ApiError(400, "invalid_max_steps",
                           "max_steps 需要 1..500 的整数。")
        return value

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

    def _read_body(self, max_bytes=MAX_BODY):
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "json_required", "请使用 JSON 提交请求。")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError as error:
            raise ApiError(400, "invalid_length", "请求长度无效。") from error
        if length < 1 or length > max_bytes:
            raise ApiError(413, "body_size", "请求内容为空或超出长度限制。")
        try:
            data = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError) as error:
            raise ApiError(400, "invalid_json", "请求内容不是有效的 JSON。") from error
        if not isinstance(data, dict):
            raise ApiError(400, "object_required", "请求需要 JSON 对象。")
        if "jsonrpc" in data:
            raise ApiError(400, "invalid_request", "本接口不接受 JSON-RPC 请求。")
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
        if path.startswith('/market/'):
            key, _, name = path.removeprefix('/market/').partition('/')
            asset = self.server.showcase.asset(key, name)
            if not asset:
                raise ApiError(404, 'preview_missing', '预览已结束，请重新打开。')
            data, mime = asset
            return self._send(200, data, mime+'; charset=utf-8', market_page=name=='index.html')
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            # 内核演示页：与作业三工作台同源，共用 /api/kernel 接口。
            "/kernel": ("kernel.html", "text/html; charset=utf-8"),
            "/kernel.html": ("kernel.html", "text/html; charset=utf-8"),
            "/kernel.css": ("kernel.css", "text/css; charset=utf-8"),
            "/kernel.js": ("kernel.js", "text/javascript; charset=utf-8"),
            # app.js 是 ES module，第 1 行就 import 这个文件；漏了它整页白屏。
            "/insights.js": ("insights.js", "text/javascript; charset=utf-8"),
            "/task-state.js": ("task-state.js", "text/javascript; charset=utf-8"),
            "/network.css": ("network.css", "text/css; charset=utf-8"),
            "/agent-access.js": ("agent-access.js", "text/javascript; charset=utf-8"),
            "/agent-icons.svg": ("agent-icons.svg", "image/svg+xml"),
            "/agent-access.css": ("agent-access.css", "text/css; charset=utf-8"),
            "/provider-icons.svg": ("provider-icons.svg", "image/svg+xml"),
            "/provider-presets.js": ("provider-presets.js", "text/javascript; charset=utf-8"),
            "/quality.js": ("quality.js", "text/javascript; charset=utf-8"),
            "/verification.js": ("verification.js", "text/javascript; charset=utf-8"),
            "/versions.js": ("versions.js", "text/javascript; charset=utf-8"),
            "/monitor.js": ("monitor.js", "text/javascript; charset=utf-8"),
            "/diagnosis.js": ("diagnosis.js", "text/javascript; charset=utf-8"),
            "/showcase.js": ("showcase.js", "text/javascript; charset=utf-8"),
            "/showcase.css": ("showcase.css", "text/css; charset=utf-8"),
            "/node-results.css": ("node-results.css", "text/css; charset=utf-8"),
            "/desk.css": ("desk.css", "text/css; charset=utf-8"),
            "/desk.js": ("desk.js", "text/javascript; charset=utf-8"),
            "/attachments.js": ("attachments.js", "text/javascript; charset=utf-8"),
            "/attachments.css": ("attachments.css", "text/css; charset=utf-8"),
            "/activity.js": ("activity.js", "text/javascript; charset=utf-8"),
            "/activity.css": ("activity.css", "text/css; charset=utf-8"),
            "/project-rail.css": ("project-rail.css", "text/css; charset=utf-8"),
            "/exchange-preview.png": ("exchange-preview.png", "image/png"),
            "/quality.css": ("quality.css", "text/css; charset=utf-8"),
            "/composer.js": ("composer.js", "text/javascript; charset=utf-8"),
            "/shell.js": ("shell.js", "text/javascript; charset=utf-8"),
            "/shell.css": ("shell.css", "text/css; charset=utf-8"),
            "/workspace.js": ("workspace.js", "text/javascript; charset=utf-8"),
            "/workspace.css": ("workspace.css", "text/css; charset=utf-8"),
            "/heliu.png": ("heliu.png", "image/png"),
            "/favicon.ico": ("heliu.png", "image/png"),
        }
        if path not in files:
            raise ApiError(404, "not_found", "找不到该页面。")
        name, content_type = files[path]
        try:
            content = (ROOT / "frontend" / name).read_bytes()
        except FileNotFoundError as error:
            raise ApiError(404, "asset_missing", "界面文件不存在。") from error
        self._send(200, content, content_type)

    def _json(self, status, response):
        # 二进制响应（ZIP 下载）直接按字节发送，不走 JSON 序列化。
        if isinstance(response, FileDownload):
            self._send(status, response.content, response.content_type, {
                "Content-Disposition": f'attachment; filename="{response.filename}"',
            })
            return
        # 二进制响应（例如团队版的 Word 报告）直接按字节发送，不走 JSON 序列化。
        if isinstance(response, (bytes, bytearray)):
            self._send(status, bytes(response),
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            return
        content = json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, content, "application/json; charset=utf-8")

    def _send(self, status, content, content_type, extra_headers=None, *, market_page=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        ancestors = "'self'" if market_page else "'none'"
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors " + ancestors)
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if content:
            self.wfile.write(content)


def default_database():
    # Both Windows entry points use the desktop workspace, including its sibling
    # controls database, journal and whitebox/ delivery directory.
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if not local:
            raise RuntimeError("缺少当前 Windows 用户数据目录，请使用 --db 明确指定工作区。")
        return Path(local) / "Heliu" / "Data" / "workflow.sqlite3"
    return ROOT / "data" / "workflow.sqlite3"


def main():
    if os.name == "nt" and len(sys.argv) == 1 and (ROOT / "scripts/launch_desktop.py").is_file():
        from scripts.launch_desktop import launch
        launch()
        return
    parser = argparse.ArgumentParser(description="合流工作台。Windows 下不带参数启动桌面应用。")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, help="明确指定独立工作区数据库")
    # auto = 有已保存的密钥就用真实模型，没有就退回演示模式（不联网、不花钱）。
    parser.add_argument("--provider", choices=("auto", "demo", "deepseek"), default="auto")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--web", action="store_true", help="单独运行浏览器调试服务，需先关闭桌面应用")
    args = parser.parse_args()
    if not ((args.desktop or args.web) and args.port == 0) and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    args.db = args.db or default_database()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    # Recovery during engine initialization can change the run state. Acquire
    # ownership before touching SQLite, regardless of which client launched us.
    try:
        with service_lease(args.db):
            serve(args)
    except ServiceAlreadyRunning:
        if args.desktop:
            print(json.dumps({"error": "workspace_in_use"}), flush=True)
        parser.exit(1, "合流工作区已打开。请直接使用已有窗口，切换运行方式前请先退出当前工作台。\n")


def serve(args):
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
    # 数据库文件为 0 字节（被清理/中断留下）会让每次请求都 OperationalError。
    # 先保留空文件再按原路径初始化，不能静默切换到另一个工作区。
    db_path = args.db
    if db_path.exists() and db_path.stat().st_size == 0:
        backup = db_path.with_name(f"{db_path.name}.empty-{int(time.time())}")
        try:
            db_path.replace(backup)
            print(f"检测到空数据库，已移到 {backup.name}，改为新建。", flush=True)
        except OSError as error:
            raise RuntimeError("工作区数据库无法备份，未切换到其他数据库。请检查目录权限。") from error
    engine = WorkflowEngine(RunStore(db_path), provider)
    # 界面上要显示的是"实际在用哪种模型"，不是启动参数名。
    provider_name = getattr(provider, "mode", "demo")
    def start(port):
        return WorkbenchServer(port, engine, provider_name, model_tiers, offline=args.provider == "demo")

    if args.desktop:
        # Private pipes tie the server lifetime to its parent. No secrets in argv.
        try:
            server = start(args.port)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (10048, 10013):
                raise
            server = start(0)
        with server:
            server.daemon_threads = False
            server.desktop_token = secrets.token_hex(32)
            print(json.dumps({"port": server.server_port, "token": server.desktop_token}), flush=True)

            def until_parent_exits():
                sys.stdin.buffer.read(1)
                server.shutdown()

            Thread(target=until_parent_exits, daemon=True, name="desktop-parent").start()
            server.serve_forever(poll_interval=0.15)
        return
    with start(args.port) as server:
        server.daemon_threads = False
        print(f"工作台 http://127.0.0.1:{server.server_port}  |  模型模式 {args.provider}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\\n工作台已关闭。")


if __name__ == "__main__":
    main()
