"""The YFS server-settings grant, held by the single production worker."""
import secrets
from threading import Lock
from time import monotonic

from flask import current_app, session

_KEY = 'server_settings_csrf'


class AdminGrants:
    def __init__(self):
        self._active = {}
        self._lock = Lock()

    def issue(self, lifetime):
        now = monotonic()
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._active = {key: end for key, end in self._active.items() if end > now}
            self._active[token] = now + lifetime
        return token

    def contains(self, token):
        with self._lock:
            return self._active.get(token, 0) > monotonic()

    def revoke(self, token):
        with self._lock:
            self._active.pop(token, None)


def revoke_admin_grant():
    token = session.pop(_KEY, None)
    grants = current_app.extensions.get('server_admin_grants')
    if token and grants:
        grants.revoke(token)


def grant_admin():
    revoke_admin_grant()
    grants = current_app.extensions['server_admin_grants']
    session[_KEY] = grants.issue(current_app.permanent_session_lifetime.total_seconds())


def admin_token():
    token = session.get(_KEY)
    return token if token and current_app.extensions['server_admin_grants'].contains(token) else None
