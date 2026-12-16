"""Local configuration storage, isolated from project data, exports and event replay."""
import ctypes
import json
import os
import sqlite3
from pathlib import Path
from threading import RLock


def _protect(value: bytes, decrypt=False):
    # Bind the entire configuration to this Windows account, never just mask tokens.
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.c_void_p)]

    source = ctypes.create_string_buffer(value)
    inp = Blob(len(value), ctypes.addressof(source))
    out = Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("无法使用当前 Windows 账户解锁或保存服务配置。")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


class ControlStore:
    """One atomic row per workbench; BEGIN IMMEDIATE also serializes other processes."""

    def __init__(self, db_path):
        self.project_path = Path(db_path).resolve()
        self.path = Path(db_path).with_suffix('.controls.sqlite3')
        self.lock = RLock()

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != 'nt':
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            os.chmod(self.path, 0o600)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('CREATE TABLE IF NOT EXISTS controls (id INTEGER PRIMARY KEY, state BLOB NOT NULL)')
        return db

    @staticmethod
    def _load(db):
        row = db.execute('SELECT state FROM controls WHERE id=1').fetchone()
        if not row:
            return {}
        raw = row[0]
        if raw.startswith(b'DP1') and os.name == 'nt':
            raw = _protect(raw[3:], True)
        elif raw.startswith(b'UN1') and os.name != 'nt':
            raw = raw[3:]
        else:
            raise ValueError("本机服务配置格式不兼容，请使用原账户打开。")
        return json.loads(raw)

    def read(self):
        with self.lock:
            if not self.path.exists():
                return {}
            db = self._open()
            try:
                return self._load(db)
            finally:
                db.close()

    def update(self, callback):
        with self.lock:
            db = self._open()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    data = self._load(db)
                    result = callback(data)
                    raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
                    blob = b'DP1' + _protect(raw) if os.name == 'nt' else b'UN1' + raw
                    db.execute('INSERT OR REPLACE INTO controls VALUES (1, ?)', (blob,))
                return result
            finally:
                db.close()
