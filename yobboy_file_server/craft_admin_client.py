"""Server-only client for the protected local-account API in Craft Launcher 0.6.1."""
from contextlib import contextmanager
from http.cookiejar import CookieJar
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

from .application_status import NoRedirect


class CraftUnavailable(Exception):
    pass


def _credentials(config):
    path = config.get('CRAFT_ADMIN_CREDENTIALS_FILE')
    if not path:
        raise CraftUnavailable
    credentials = json.loads(Path(path).read_text(encoding='utf-8'))
    user, password = credentials['username'], credentials['password']
    if not isinstance(user, str) or not user or not isinstance(password, str) or not password:
        raise CraftUnavailable
    return {'user': user, 'password': password, 'next': 'admin/'}


@contextmanager
def _launcher_session(config):
    base = config.get('CRAFT_INTERNAL_URL', '').rstrip('/')
    cookies = CookieJar()
    # Never send service credentials through an environment proxy or to a redirect.
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(cookies), NoRedirect())

    def send(path, data=None, headers=None):
        return opener.open(Request(base + path, data=data, headers=headers or {}), timeout=4)

    try:
        url = urlsplit(base)
        if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.path or url.query or url.fragment:
            raise CraftUnavailable
        try:
            with send('/auth/login', urlencode(_credentials(config)).encode()):
                raise CraftUnavailable
        except HTTPError as response:
            with response:
                if response.code != 303 or not any(cookie.name == 'craft_session' for cookie in cookies):
                    raise CraftUnavailable from None
        try:
            yield send, cookies
        finally:
            try:
                with send('/auth/logout', b''):
                    pass
            except OSError:
                pass
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise CraftUnavailable from error


def craft_admin_status(config):
    with _launcher_session(config) as (send, _):
        with send('/admin/api/status') as response:
            data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get('status'), dict):
            raise CraftUnavailable
        apps = data['status'].get('apps')
        if not isinstance(apps, list) or not all(isinstance(app, dict) for app in apps):
            raise CraftUnavailable
        return data


def craft_admin_action(config, app, action, version):
    with _launcher_session(config) as (send, cookies):
        with send('/admin/'):
            pass
        csrf = next((cookie.value for cookie in cookies if cookie.name == 'craft_csrf'), None)
        if not csrf:
            raise CraftUnavailable
        payload = {'version': version} if version else {}
        try:
            with send(f'/admin/api/apps/{app}/{action}', json.dumps(payload).encode(),
                      {'Content-Type': 'application/json', 'X-Craft-CSRF': csrf}) as response:
                if response.status != 202:
                    raise CraftUnavailable
        except HTTPError as error:
            with error:
                if error.code not in (400, 404, 409):
                    raise CraftUnavailable from None
                try:
                    body = json.loads(error.read(1024))
                except ValueError:
                    body = None
                return error.code, body.get('error') if isinstance(body, dict) else None
        return 202, None
