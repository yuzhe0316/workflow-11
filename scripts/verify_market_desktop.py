"""Run packaged UI checks on an isolated copy of the verified V1 market or a fresh finance fixture."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import default_database
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine, node_outputs

rid = 'wb-71b92bec79'
db = default_database()
with TemporaryDirectory(prefix='heliu-preview-',ignore_cleanup_errors=True) as folder:
    local = Path(folder)/'AppData/Local/Heliu/Data'
    local.mkdir(parents=True)
    engine = WhiteboxEngine(RunStore(local/'workflow.sqlite3'))
    if '--finance' in sys.argv:
        run = engine.create_run('知衡 · 校园财务', '做一个学校财务系统，前后端分离，支持报销、预算、数据可视化和审计。',
                                variant='finance', review_policy='strict')
        for stage in ('design_review', 'review'):
            check = engine.run_all(run['id'])
            assert check['status']=='waiting_human' and check['stage']==stage, check.get('error')
            engine.command(run['id'], 'approve', check['version'])
        check = engine.run_all(run['id'])
        assert check['delivery_status']=='verified' and check['budget']['used']==0
        finance = run['id']
    else:
        finance = ''
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as src:
            state = json.loads(src.execute("SELECT snapshot FROM runs WHERE id=?", (rid,)).fetchone()[0])
            state['version'] = 0
            engine.store.append(state, 'run.created', '本机界面验证')
            with engine.store._write_connection() as output:
                for row in src.execute("SELECT * FROM model_requests WHERE run_id=?", (rid,)):
                    output.execute("INSERT INTO model_requests VALUES("+','.join(['?']*len(row))+")",row)
        source = db.parent/'whitebox'/rid
        for name in [node_outputs.FILENAME, state['package']['path']]:
            target = engine._workspace(state)/name
            assert target.resolve().is_relative_to(local.resolve())
            target.parent.mkdir(exist_ok=True,parents=True)
            target.write_bytes((source/name).read_bytes())
        assert engine.get_run(rid)['node_handoffs']
    if '--attachments' in sys.argv:
        from zipfile import ZipFile
        with ZipFile(Path(folder)/'requirements.docx','w') as doc:
            doc.writestr('word/document.xml','''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                <w:body><w:p><w:r><w:t>订单验收要求</w:t></w:r></w:p>
                <w:tbl><w:tr><w:tc><w:p><w:r><w:t>取消订单后恢复库存</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
                </w:body></w:document>''')
    subprocess.run(['node','scripts/verify_showcase.cjs'],cwd=ROOT,check=True,
                   env=dict(os.environ,HELIU_TEST_MARKET_ROOT=folder, HELIU_TEST_FINANCE=finance))
    if '--attachments' in sys.argv:
        from workflow.chat_attachments import prepare
        docs, images, labels = prepare(json.loads((Path(folder)/'sent.json').read_text('utf-8')), '@codex')
        assert len(docs)==len(images)==1 and len(labels)==2
