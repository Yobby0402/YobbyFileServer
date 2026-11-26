"""Keep Windows approval authority outside the filesystem served by the file manager.

Each configuration has one atomic HKCU value. SQL only runs against the fixed in-memory
schema; saved rows are bound as data. A named mutex spans the read/modify/publish cycle.
"""
from contextlib import contextmanager
import json
import sqlite3
import winreg

from ..design_locks import windows_mutex
from .access import Access, _SCHEMA

# Rows use the fixed v1 column order. An incompatible schema gets a new key and fresh consent.
HIVE_KEY = r'Software\YobboyFileServer\ExternalDesignAccess\v1'
TABLES = ('settings', 'clients', 'requests', 'grants')


class RegistryAccess(Access):
    def __init__(self, name):
        self.name = name

    def snapshot(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HIVE_KEY) as key:
                return winreg.QueryValueEx(key, self.name)[0]
        except FileNotFoundError:
            return None

    @property
    def exists(self):
        return self.snapshot() is not None

    def separate_from(self, root):
        return True  # No path in the file library addresses an HKCU value.

    @contextmanager
    def transaction(self):
        with windows_mutex('consent:' + self.name):
            db = sqlite3.connect(':memory:')
            db.row_factory = sqlite3.Row
            try:
                for stmt in _SCHEMA:
                    db.execute(stmt)
                raw = self.snapshot()
                saved = json.loads(raw) if raw else {}
                for table in TABLES:
                    if rows := saved.get(table):
                        placeholders = ','.join('?' for _ in rows[0])
                        db.executemany(f'INSERT INTO {table} VALUES({placeholders})', rows)
                original = db.total_changes
                yield db
                if db.total_changes != original:
                    state = {t: [tuple(r) for r in db.execute('SELECT * FROM ' + t)] for t in TABLES}
                    blob = json.dumps(state, separators=(',', ':')).encode()
                    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, HIVE_KEY) as key:
                        winreg.SetValueEx(key, self.name, 0, winreg.REG_BINARY, blob)
            finally:
                db.close()
