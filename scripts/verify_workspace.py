"""Integration checks on a temporary workbench and a local mock Chat Completions server."""
import io
import json
import os
import sys
import tempfile
import threading
import zipfile
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import WorkbenchServer
from verify_models import MockChat, KEY
from workflow.engine import WorkflowEngine
from workflow.provider import DemoProvider
from workflow.store import RunStore


def verify(db_path):
    mock = ThreadingHTTPServer(('127.0.0.1', 0), MockChat)
    mock.requests = []
    server = WorkbenchServer(0, WorkflowEngine(RunStore(db_path), DemoProvider()), 'demo', DemoProvider.model_tiers)
    servers = [server, mock]
    for service in servers:
        threading.Thread(target=service.serve_forever, args=(0.05,), daemon=True).start()

    def request(path, data=None, status=200, origin=None):
        conn = HTTPConnection('127.0.0.1',server.server_port,timeout=25)
        headers = {'Content-Type':'application/json'}
        if origin:
            headers['Origin'] = origin
        try:
            conn.request('POST' if data is not None else 'GET', path,
                         None if data is None else json.dumps(data).encode(), headers)
            response = conn.getresponse()
            raw = response.read()
            assert KEY.encode() not in raw
            assert response.status == status, (path,response.status,raw[:180])
            return json.loads(raw) if 'application/json' in response.getheader('Content-Type') else raw
        finally:
            conn.close()

    try:
        models, mcp = '/api/settings/models','/api/settings/mcp'
        assert request('/api/info')['workspace']
        for name in ('/', '/agent-icons.svg', '/agent-access.js', '/agent-access.css', '/workspace.css', '/workspace.js', '/insights.js', '/style.css', '/app.js'):
            assert request(name)
        request(models, dict(action='probe'), 403, 'https://example.invalid')
        request(models, dict(jsonrpc='2.0',action='probe'), 400)
        assert not request(models)['custom_ready']
        run = request('/api/runs',dict(title='本机验证', idea='验证档案', flow='whitebox'),201)
        base = '/api/runs/'+run['id']
        journal = base+'/journal'
        inventory = request('/api/settings/agents')
        assert len(inventory['items']) >= 84
        assert all('argv' not in item for item in inventory['items'])
        args = '?agent=codex&version='+str(run['version'])
        preview = request(base+'/handoff'+args)
        archive = zipfile.ZipFile(io.BytesIO(request(base+'/handoff.zip'+args)))
        assert preview['brief'] == archive.read('TASK.md').decode()
        assert not preview['files']
        request(base+'/handoff'+args+'&task=missing',status=400)
        request(base+'/handoff'+args+'&version=0',status=400)
        request(base+'/handoff?agent=codex&version=-1',status=400)
        request(base+'/handoff?agent=unknown&version=0',status=400)
        request(base+'/terminal'+args, status=403)
        terminal = dict(confirm='new-snapshot')
        request(base+'/terminal'+args,terminal,403,'https://example.invalid')
        origin='http://127.0.0.1:'+str(server.server_port)
        request(base+'/handoff'+args+'&source=yes',status=400)
        request(base+'/terminal?agent=zcode&version='+str(run['version']),terminal,400,origin)
        request(base+'/terminal'+args,dict(**terminal, command='not-allowed'),400,origin)
        with patch('workflow.agent_access.open_terminal',return_value={'folder':'stub'}) as op:
            assert request(base+'/terminal'+args,terminal,200,origin)['folder']=='stub'
            op.assert_called_once()
            assert zipfile.ZipFile(io.BytesIO(op.call_args.args[0])).testzip() is None
        assert request(journal)['inspection']['status'] == 'pending'
        item = request(journal,dict(action='add',kind='question',text='如何拆解任务？',node='planning'))
        roles=['planning.pm','planning.scheduler','planning.estimator']
        question = dict(action='consult',parentId=item['entryId'],roles=roles)
        request(journal,question,400)
        url='http://127.0.0.1:'+str(mock.server_port)+'/v1'
        state=request(models,dict(action='save',name='模拟接口',url=url,key=KEY,model='fake',make_default=True))
        assert state['custom_ready'] and request('/api/info')['provider']=='compatible'
        saved=state['services'][0]['id']
        request(models,dict(action='bind',id=roles[0],prompt='核对范围',memory='偏好小批次交付'))
        request(models,dict(action='team_save',name='计划组',roles=roles))
        group=request(models)['teams'][0]
        assert group['roles']==roles
        assert not mock.requests
        response=request(journal,question)
        assert not response['unanswered']
        assert len(mock.requests)==3
        assert sum('role_memory' in req[2]['messages'][1]['content'] for req in mock.requests)==1
        assert all(r['isAgent'] and r['parentId']==item['entryId'] for r in response['entries'][1:])
        assert len(response['entries'])==4
        request(journal,dict(action='resolve',id=item['entryId']))
        request(journal,question,400)
        assert request(base)['version']==run['version']
        result=zipfile.ZipFile(io.BytesIO(request(base+'/dossier.zip')))
        assert len(result.namelist())==7
        assert b'mock reply' in result.read('journal.md')
        request(models,dict(action='team_remove',id=group['id']))
        request(models,dict(action='assign_all',id=''))
        request(models,dict(action='delete',id=saved))
        row=request(mcp,dict(action='save',transport='stdio',name='本机项目',command='heliu-local'))
        server_id=row['saved_id']
        probe=request(mcp,dict(action='probe',id=server_id))
        assert probe['servers'][0]['last_test']['tool_count']==3
        response=request(mcp,dict(action='call',id=server_id,tool='list_projects',arguments={}))
        assert response['result']['structuredContent']['projects'][0]['run_id']==run['id']
        request(mcp,dict(action='delete',id=server_id))
        assert not request(mcp)['servers']
        if os.name=='nt':
            assert KEY.encode() not in server.workspace.store.path.read_bytes()
    finally:
        for service in servers:
            service.shutdown()
            service.server_close()


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{'NO_PROXY':'*','no_proxy':'*'}):
        verify(Path(folder)/'workflow.sqlite3')
    print('OK: local settings, real HTTP routing to mock agents, scoped memory, group replies, archive, MCP')
