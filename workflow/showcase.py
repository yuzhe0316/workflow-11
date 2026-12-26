"""Session-scoped previews of verified, locally reproducible split applications."""
from email.message import Message
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import re
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
from zipfile import BadZipFile, ZipFile

from .whitebox import split

MARKET_THUMBNAIL = '09ec00f4011415d6784e5fee568ada3808c01437bc96c3af67639149312b2162'
ASSETS = {'index.html': 'text/html', 'app.js': 'text/javascript', 'style.css': 'text/css'}


def _approved_files(run):
    package = run.get('package') or {}
    if (run.get('replay') or run.get('status') != 'completed' or run.get('delivery_status') != 'verified'
            or not package.get('verified') or not package.get('sha256') or run.get('variant') not in ('resource', 'finance')):
        raise ValueError('此交付物不支持预览。')
    # The exact same installed renderer and allowlisted data as the cold-start gate.
    # Never load scripts from the ZIP, a previous session or the project's working folder.
    split.verify_contract(run, split.get_profile(run))
    return split.sources(run)


class _Session:
    def __init__(self, files, key):
        self.tmp = TemporaryDirectory(prefix='heliu-preview-')
        self.finance_cookie = None
        try:
            folder = Path(self.tmp.name)
            db = folder / 'preview.sqlite3'
            source = folder / 'server.py'
            source.write_bytes(files['backend/server.py'].encode())
            spec = spec_from_file_location('_heliu_preview_' + key, source)
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
            module.initialize(db)
            self.server = SimpleNamespace(db=db, database=db, server_port=0)
            self.handler = module.Handler
            self.assets = {name: files['frontend/' + name] for name in ASSETS}
            self.assets['index.html'] = (self.assets['index.html'].replace('src="/app.js"', 'src="./app.js"')
                                         .replace('href="/style.css"', 'href="./style.css"'))
            self.assets['app.js'] = self.assets['app.js'].replace("'/api/", "'/api/showcase/" + key + "/")
        except Exception:
            self.tmp.cleanup()
            raise

    def request(self, method, route, headers, body):
        # Invoke the delivered handler in memory. No extra listener, cookies or desktop credentials.
        if method not in ('GET', 'POST') or not re.fullmatch(r'[a-z0-9_/-]{1,120}', route):
            return 404, dict(error='未知预览操作。')
        request = self.handler.__new__(self.handler)
        request.command, request.path, request.server = method, '/api/' + route, self.server
        request.headers = Message()
        request.headers['Host'] = '127.0.0.1:0'
        # This preview is its own in-memory client. Never forward desktop or sibling cookies.
        if self.finance_cookie:
            request.headers['Cookie'] = self.finance_cookie
        for name in ('X-User', 'X-Finance-Role'):
            for value in headers.get_all(name, []):
                request.headers[name] = value
        payload = json.dumps(body, ensure_ascii=False).encode() if method == 'POST' else b''
        request.rfile = BytesIO(payload)
        request.headers['Content-Type'] = 'application/json'
        request.headers['Content-Length'] = str(len(payload))
        result = 503, dict(error='预览未返回数据。')

        def capture(status, data):
            nonlocal result
            result = status, data

        request.reply = request._reply = capture
        getattr(request, 'do_' + method)()
        cookie = getattr(request, 'response_cookie', None)
        if cookie and cookie.startswith("heliu_finance="):
            self.finance_cookie = cookie.split(";", 1)[0] if "Max-Age=0" not in cookie else None
        return result


class Showcase:
    def __init__(self):
        self.lock = RLock()
        self.sessions = {}

    def describe(self, run):
        run.pop('preview_app', None)
        run.pop('market_available', None)
        try:
            _approved_files(run)
        except (ValueError, KeyError, OSError, TypeError, AttributeError, IndexError):
            return
        domain = 'finance' if run['variant'] == 'finance' else run['architecture']['domain']
        run['preview_app'] = dict(title=run['title'], domain=domain)
        run['market_available'] = run['package']['sha256'] == MARKET_THUMBNAIL

    def start(self, engine, run_id, digest):
        run = engine.get_run(run_id)
        try:
            files = _approved_files(run)
            if digest != run['package']['sha256']:
                raise ValueError
            payload, _ = engine.package_bytes(run_id)
            if sha256(payload).hexdigest() != digest:
                raise ValueError
            with ZipFile(BytesIO(payload)) as archive:
                names = archive.namelist()
                for name, text in files.items():
                    path = 'solution/' + name
                    expected = text.encode()
                    if (names.count(path) != 1 or archive.getinfo(path).file_size != len(expected)
                            or archive.read(path) != expected):
                        raise ValueError
        except (ValueError, KeyError, OSError, TypeError, AttributeError, IndexError, BadZipFile):
            return 409, dict(error='交付包与当前验收记录或本机模板不一致，请查看原始交付包。')
        with self.lock:
            key = token_hex(16)
            session = _Session(files, key)
            if len(self.sessions) >= 4:
                self.sessions.pop(next(iter(self.sessions))).tmp.cleanup()
            self.sessions[key] = session
            return 200, dict(session=key)

    def asset(self, key, name):
        with self.lock:
            if key in self.sessions and name in ASSETS:
                return self.sessions[key].assets[name].encode(), ASSETS[name]

    def request(self, method, path, headers, body):
        key, _, route = path.partition('/')
        with self.lock:
            session = self.sessions.get(key)
            if not session:
                return 410, dict(error='预览已结束，请重新打开。')
            if route == 'close' and method == 'POST':
                self.sessions.pop(key).tmp.cleanup()
                return 200, dict(closed=True)
            return session.request(method, route, headers, body)

    def close(self):
        with self.lock:
            while self.sessions:
                self.sessions.popitem()[1].tmp.cleanup()
