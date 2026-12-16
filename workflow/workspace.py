"""Local control plane, distinct from the workflow's immutable evidence."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from .control_store import ControlStore
from .journal import Journal
from .model_hub import ModelHub
from .tool_mcp import mcp_action, mcp_public


class Workspace:
    def __init__(self, engine, *, offline=False):
        self.offline = offline
        self.store = ControlStore(engine.store.path)
        self.hub = ModelHub(self.store, engine.provider, offline=offline)
        self.journal = Journal(engine.store.path)
        engine.provider = self.hub

    def settings(self, section, data=None):
        if section == 'preferences':
            from .preferences import preferences
            return preferences(self.store, data)
        if section == 'models':
            if data and data.get("action") in ("team_save", "team_remove"):
                self._save_team(data)
                data = None
            config = self.hub.public() if data is None else self.hub.action(data)
            return {**config, "teams": self.store.read().get("teams", [])}
        if section == 'mcp':
            return mcp_public(self.store) if data is None else mcp_action(self.store, data)
        raise ValueError('未知的工作台配置。')

    def _save_team(self, data):
        def update(state):
            teams = state.setdefault("teams", [])
            team = next((t for t in teams if t["id"] == data.get("id")), None)
            if data.get("id") and not team:
                raise ValueError("小组不存在，请重新加载。")
            if data["action"] == "team_remove":
                if not team:
                    raise ValueError("请选择要移除的小组。")
                teams.remove(team)
                return
            name, roles = data.get("name"), data.get("roles")
            if not isinstance(name, str) or not name.strip() or len(name) > 40:
                raise ValueError("小组名称为 1 至 40 个字符。")
            if (not isinstance(roles, list) or not 1 <= len(roles) <= 3
                    or any(not isinstance(k, str) or k not in allowed for k in roles)
                    or len(set(roles)) != len(roles)):
                raise ValueError("请选择 1 至 3 个不同角色。")
            if not team:
                if len(teams) >= 20:
                    raise ValueError("最多可保存 20 个小组。")
                team = {"id": uuid4().hex}
                teams.append(team)
            team.update(name=name.strip(), roles=roles)
        allowed = {r["id"] for r in self.hub.public()["roles"]}
        self.store.update(update)

    def project(self, run):
        from .inspection import inspect_run
        from .parallel_plan import plan
        try:
            parallel = plan(run, [])
        except ValueError as exc:
            parallel = {"error": str(exc), "waves": []}
        return {**self.journal.public(run), "inspection": inspect_run(run), "parallel": parallel}

    def consult(self, run, data):
        """Project context is limited to the question, title and phase. The hub adds explicit role preferences."""
        previous = self.journal.public(run)
        question = next((entry for entry in previous['entries']
                         if entry['id'] == data.get('parentId') and entry['kind'] == 'question'), None)
        if not question or question['resolved']:
            raise ValueError('请选择当前项目中待回复的问题。')
        ids = data.get('roles')
        roles = {r['id']: r for r in self.hub.public()['roles']}
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 3 or
                any(not isinstance(k, str) or k not in roles or not roles[k]['ready'] for k in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('请选择 1 至 3 个已配置模型的不同角色。')
        content = dict(kind='consult', title=run['title'], question=question['text'], phase=question['node'])

        def answer(key):
            name = roles[key]['name']
            try:
                response = self.hub.generate(key, f'从{name}职责回答讨论中的问题。仅返回 JSON 对象，'
                                            '用 answer 字段提供简明建议与验证办法，不声称做过实际测试。', content, 'balanced')
                text = response['data']['answer']
                if not isinstance(text, str) or not text.strip() or len(text) > 12000:
                    raise ValueError
                return f"{name} · {response['model']}"[:180], text
            except Exception:
                # Never expose a remote provider's raw exception or treat it as a response.
                return name, None

        errors = []
        with ThreadPoolExecutor(max_workers=len(ids)) as workers:
            for author, text in workers.map(answer, ids):
                if text is None:
                    errors.append(author)
                else:
                    self.journal.add_agent(run, text=text, node=question['node'], author=author, parent_id=question['id'])
        return {**self.journal.public(run), 'unanswered': errors}
