from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import sqlite3
import time

from ..paths import config_path


class Denied(ValueError):
    pass


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def installed_access(config_file=None):
    key = digest(os.path.normcase(str(Path(config_file or config_path()).resolve())))
    if os.name == 'nt':
        from .registry import RegistryAccess
        return RegistryAccess(key)
    return Access(Path.home() / '.local/share/YobboyFileServer/external-ai' / key / 'access.db')


def folder_identity(folder):
    if not folder or not folder.is_dir():
        return ''
    info = folder.stat()
    # Windows st_ctime_ns is creation time on the supported Python runtime, not directory modification time.
    birth = getattr(info, 'st_birthtime_ns', info.st_ctime_ns) if os.name == 'nt' else 0
    return f'{info.st_dev}:{info.st_ino}:{birth}' if info.st_ino else ''


_SCHEMA = (
    'CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, library TEXT, folder TEXT, enabled INTEGER, epoch INTEGER, identity TEXT)',
    'CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY, name TEXT, redirects TEXT, created REAL)',
    '''CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, client TEXT, remote TEXT, redirect TEXT, challenge TEXT,
       resource TEXT, deadline REAL, status TEXT, code TEXT UNIQUE, code_expires REAL)''',
    'CREATE TABLE IF NOT EXISTS grants(client TEXT PRIMARY KEY, resource TEXT, access TEXT UNIQUE, refresh TEXT UNIQUE, expires REAL)',
)


class Access:
    """SQLite transactions coordinate the desktop and server processes, including the final file commit."""
    def __init__(self, path):
        self.path = Path(path)

    @property
    def exists(self):
        return self.path.is_file()

    def separate_from(self, root):
        return not self.path.resolve().is_relative_to(root)

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        finally:
            db.close()

    @staticmethod
    def settings(db):
        return db.execute('SELECT * FROM settings WHERE id=1').fetchone()

    def configure(self, library, folder, enabled):
        root = Path(library).resolve()
        directory = Path(folder).resolve() if folder else None
        identity = folder_identity(directory)
        if not self.separate_from(root):
            raise ValueError('授权状态不能位于普通文件库内，请选择独立的文件库')
        if (enabled and not identity) or (directory and not directory.is_relative_to(root)):
            raise ValueError('请选择文件库内的现有目录')
        with self.transaction() as db:
            for stmt in _SCHEMA:
                db.execute(stmt)
            old = self.settings(db)
            location = str(directory) if directory else ''
            if old and (old['library'], old['folder'], old['enabled'], old['identity']) == (str(root), location, bool(enabled), identity):
                return
            if old and (old['library'], old['folder'], old['identity']) != (str(root), location, identity):
                db.execute('DELETE FROM grants')
                db.execute("UPDATE requests SET status='denied',code=NULL")
            else:
                # Pause cancels undecided prompts, not an approval/code still within its original lifetime.
                db.execute("UPDATE requests SET status='denied' WHERE status='pending'")
            db.execute('INSERT OR REPLACE INTO settings VALUES(1,?,?,?,?,?)',
                       (str(root), location, bool(enabled), old['epoch'] + 1 if old else 1, identity))

    def configuration(self):
        if self.exists:
            with self.transaction() as db:
                return dict(self.settings(db))
        return {'enabled': False, 'library': '', 'folder': ''}

    def _current(self, db, library):
        s = self.settings(db)
        if not s or not s['enabled'] or Path(s['library']) != Path(library).resolve():
            raise Denied()
        folder = Path(s['folder'])
        if (not self.separate_from(Path(s['library'])) or folder_identity(folder) != s['identity']
                or folder.resolve() != folder or not folder.is_relative_to(Path(s['library']))):
            db.execute('DELETE FROM grants')
            db.execute("UPDATE requests SET status='denied',code=NULL")
            db.execute('UPDATE settings SET enabled=0,epoch=epoch+1')
            raise Denied()
        return s

    @contextmanager
    def enabled_transaction(self, library):
        with self.transaction() as db:
            try:
                settings = self._current(db, library)
            except Denied:
                pass  # Commit directory invalidation before reporting denial to any caller.
            else:
                yield db, settings
                return
        raise Denied()

    def active(self, library):
        if not self.exists:
            return False
        try:
            with self.enabled_transaction(library):
                return True
        except Denied:
            return False

    @contextmanager
    def grant(self, token, resource, library, epoch=None):
        with self.enabled_transaction(library) as (db, s):
            row = db.execute('SELECT client FROM grants WHERE access=? AND resource=? AND expires>?',
                             (digest(token), resource, time.time())).fetchone()
            if not row or (epoch is not None and epoch != s['epoch']):
                raise Denied()
            yield Path(s['folder']), s['epoch']

    def pending(self):
        if not self.exists:
            return []
        with self.transaction() as db:
            return [dict(r) for r in db.execute('''SELECT r.id,c.name,r.remote,r.deadline,s.folder FROM requests r
                JOIN clients c ON r.client=c.id JOIN settings s ON s.id=1
                WHERE s.enabled=1 AND r.status='pending' AND r.deadline>? ORDER BY r.deadline''', (time.time(),))]

    def decide(self, request_id, allowed):
        with self.transaction() as db:
            db.execute("UPDATE requests SET status=?,code_expires=? WHERE id=? AND status='pending' AND deadline>?",
                       ('allowed' if allowed else 'denied', time.time() + 60, request_id, time.time()))

    def dismiss_pending(self):
        if self.exists:
            with self.transaction() as db:
                db.execute("UPDATE requests SET status='denied' WHERE status='pending'")

    def clients(self):
        if not self.exists:
            return []
        with self.transaction() as db:
            return [dict(r) for r in db.execute("""SELECT id,name FROM clients WHERE id IN
                (SELECT client FROM grants UNION SELECT client FROM requests
                 WHERE status IN ('allowed','issued') AND code_expires>?) ORDER BY name""", (time.time(),))]

    def revoke(self, client):
        with self.transaction() as db:
            db.execute('DELETE FROM grants WHERE client=?', (client,))
            db.execute("UPDATE requests SET status='denied',code=NULL WHERE client=?", (client,))
