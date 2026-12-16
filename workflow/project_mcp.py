"""Read-only stdio MCP service for a local 合流 workbench. No provider, shell or network."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys


def definition(name, description, needs_id=True):
    return {
        'name': name, 'description': description,
        'annotations': {'readOnlyHint': True, 'openWorldHint': False},
        'inputSchema': {'type': 'object', 'additionalProperties': False,
                        'properties': {'run_id': {'type': 'string', 'description': '运行编号'}} if needs_id else {},
                        'required': ['run_id'] if needs_id else []}
    }


TOOLS = [
    definition('list_projects', '列出最近 30 个项目的运行编号、名称和状态。', False),
    definition('task_graph', '返回项目的任务依赖、工时与关联需求编号。'),
    definition('verify_delivery', '读取归档校验状态和各节点的执行结果，不重新执行测试。'),
]


def query(path, name, args):
    if not isinstance(args, dict) or name not in [t['name'] for t in TOOLS]:
        raise ValueError
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)
    try:
        db.execute('PRAGMA query_only=ON')
        if name == 'list_projects':
            if args:
                raise ValueError
            rows = db.execute("SELECT id, json_extract(snapshot,'$.title'), json_extract(snapshot,'$.status') "
                              "FROM runs ORDER BY updated_at DESC LIMIT 30")
            return {'projects': [dict(run_id=i, title=t, status=s) for i, t, s in rows]}
        if set(args) != {'run_id'} or not isinstance(args['run_id'], str):
            raise ValueError
        row = db.execute('SELECT snapshot FROM runs WHERE id=?', (args['run_id'],)).fetchone()
        if not row:
            raise ValueError
        run = json.loads(row[0])
        if name == 'task_graph':
            return {'tasks': [{k: item.get(k) for k in ('id','title','depends_on','estimate_hours','requirement_ids')}
                              for item in (run.get('work_plan') or [])]}
        return {'status': run.get('status'), 'package_verified': (run.get('package') or {}).get('verified'),
                'nodes': [{k: n.get(k) for k in ('code','title','status')} for n in run.get('nodes', [])]}
    finally:
        db.close()


def serve(path, incoming, outgoing):
    for line in incoming:
        request_id = None
        try:
            data = json.loads(line)
            if not isinstance(data, dict) or 'id' not in data:
                continue
            request_id = data['id']
            method = data.get('method')
            if method == 'initialize':
                version = (data.get('params') or {}).get('protocolVersion')
                result = {'protocolVersion': version if version in ('2025-03-26','2025-06-18','2024-11-05') else '2025-11-25',
                          'serverInfo': {'name': '合流', 'version': '1.0'}, 'capabilities': {'tools': {}}}
            elif method == 'tools/list':
                result = {'tools': TOOLS}
            elif method == 'tools/call':
                params = data.get('params', {})
                try:
                    body = query(path, params['name'], params.get('arguments', {}))
                    result = {'content': [{'type': 'text', 'text': json.dumps(body, ensure_ascii=False)}],
                              'structuredContent': body, 'isError': False}
                except (sqlite3.Error, ValueError, KeyError, TypeError):
                    result = {'isError': True, 'content': [{'type':'text','text':'未找到项目或参数无效，请先调用 list_projects。'}]}
            elif method == 'ping':
                result = {}
            else:
                raise LookupError
            response = {'result': result}
        except LookupError:
            response = {'error': {'code': -32601, 'message': '未知方法'}}
        except (ValueError, AttributeError, TypeError):
            response = {'error': {'code': -32600, 'message': '无效请求'}}
        print(json.dumps(dict(jsonrpc='2.0', id=request_id, **response), ensure_ascii=False), file=outgoing, flush=True)


if __name__ == '__main__':
    serve(Path(sys.argv[1]), sys.stdin, sys.stdout)
