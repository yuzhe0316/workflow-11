"""Read-only case study with a disposable SQLite store for classroom transactions."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import RLock
from zipfile import ZipFile, ZIP_DEFLATED

from .whitebox import delivery_store, exchange, split

ROOT = Path(__file__).resolve().parents[1]


class Showcase:
    def __init__(self):
        self.lock = RLock()
        self.tmp = self.db = self.market = None

    def close(self):
        with self.lock:
            if self.tmp:
                self.tmp.cleanup()
                self.tmp = self.db = None

    def load(self):
        with self.lock:
            if self.market:
                return
            data = json.loads((ROOT / 'config/exchange-showcase.json').read_bytes())
            profile = exchange.profile(False, data['catalog'])
            files = delivery_store.bind(dict(id=data['run'], storage_schema=1, variant='resource',
                                        architecture=dict(domain='exchange')), profile.render('闲置市集', 'blue'))
            # The receipt uses the original coding manifest order, including the instance marker.
            if split.signature(files) != data['sources']:
                raise ValueError('演示源码与历史回执不一致。')
            # Only the installed module is loaded. No project files or archive code are executed.
            spec = spec_from_file_location('_heliu_demo_market', ROOT / 'workflow/exchange/server.py')
            market = module_from_spec(spec)
            spec.loader.exec_module(market)
            market.CONFIG = dict(domain='exchange', brand='闲置市集', api_only=False, **data['catalog'])
            market.PUBLIC = {k:market.CONFIG[k] for k in ('title','brand','categories')}
            market.FINGERPRINT = sha256(json.dumps(market.CONFIG, sort_keys=True).encode()).hexdigest()
            self.files, self.data, self.market = files, data, market

    def download(self):
        self.load()
        buf = BytesIO()
        with ZipFile(buf, 'w', ZIP_DEFLATED) as z:
            for name, text in self.files.items():
                z.writestr('solution/' + name, text.encode())
            z.writestr('solution/启动演示.cmd', '@echo off\r\ncd /d "%~dp0"\r\npython backend/server.py --db demo.sqlite3\r\npause\r\n')
            z.writestr('README.txt', '闲置市集 · 课堂演示提取版，含原项目六个文件和实跑摘要，非原始封存包。\n'
                       '解压后用 Python 3.11+ 运行 solution/启动演示.cmd，浏览器打开 http://127.0.0.1:8765 。\n'
                       '或在 solution 下运行 python backend/server.py --db demo.sqlite3 。\n'
                       '切换 Bob 购买，Alice 交付，Bob 收货。使用模拟身份，不涉及真实支付。')
            z.writestr('evidence.json', json.dumps(self.data, ensure_ascii=False, indent=2))
        return buf.getvalue()

    def request(self, method, route, user, body):
        self.load()
        with self.lock:
            m = self.market
            try:
                if method == 'POST' and route == 'reset':
                    self.close()
                if self.tmp is None:
                    tmp = TemporaryDirectory(prefix='heliu-market-')
                    db = Path(tmp.name) / 'market.sqlite3'
                    m.initialize(db)
                    self.tmp, self.db = tmp, db
                if method == 'POST' and route == 'reset':
                    return 200, dict(ready=True)
                if user not in m.USERS:
                    return 403, dict(error='请选择有效的演示身份。')
                if method == 'GET' and route == 'dashboard':
                    return 200, m.dashboard(self.db, user)
                hit = re.fullmatch(r'listings/([1-9][0-9]{0,17})/buy|orders/([1-9][0-9]{0,17})/(cancel|handover|confirm)', route)
                if method != 'POST' or (not hit and route != 'listings'):
                    return 404, dict(error='找不到演示操作。')
                action = (hit[3] or 'buy') if hit else 'publish'
                key = int(hit[1] or hit[2]) if hit else None
                return (201 if action in ('publish','buy') else 200), m.change(self.db, user, body, action, key)
            except m.Invalid as error:
                return error.code, dict(error=str(error))
