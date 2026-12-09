"""The shared, read-only application directory, independent of the Craft runtime."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from typing import NamedTuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from flask import abort, jsonify, render_template, request, url_for

CRAFT_CATALOG = json.loads(Path(__file__).with_name('craft_catalog.json').read_text(encoding='utf-8'))['apps']


class SiteApp(NamedTuple):
    id: str
    name: str
    path: str
    tagline: str
    color: str


YFS_APPS = (
    SiteApp('files', '文件浏览器', '/file_browser', '浏览、检索与共享文件', '#18765d'),
    SiteApp('workbench', 'YFS 工作台', '/workbench/', '工作区和模块导航', '#365cbe'),
    SiteApp('tasks', 'ToDo 任务管理', '/todo/v2', '任务与会议', '#375fb3'),
    SiteApp('voice-notes', '语音笔记', '/voice-notes', '录音、转写与笔记', '#a64482'),
    SiteApp('compare', '产品对比', '/product_compare', '比较产品参数', '#654eac'),
    SiteApp('erp', '本地离线 ERP', '/erp', '物料、工单和生产流程', '#946221'),
    SiteApp('drawio', 'Draw.io 编辑器', '/drawio_main', '流程图与架构图', '#b34f27'),
    SiteApp('serial', '串口调试助手', '/serial_tool', '串口设备与日志', '#197485'),
    SiteApp('games', '游戏', '/games', '', '#91478d'),
    SiteApp('settings', '服务器设置', '/server-settings', '管理员设置', '#456477'),
)
LOGIN_TARGETS = frozenset(app.path for app in YFS_APPS)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def craft_state(config):
    internal = config.get('CRAFT_INTERNAL_URL')
    public = config.get('CRAFT_PUBLIC_URL', '').rstrip('/')
    if not internal or urlsplit(public).scheme != 'https' or not urlsplit(public).netloc:
        return {}, None
    private_status = False
    try:
        # The native Launcher calculates state from the active release. This GET neither
        # opens the application nor runs any of the updater's management actions.
        with build_opener(NoRedirect).open(f'{internal}/status.json', timeout=0.7) as response:
            apps = json.load(response)['apps']
        if not isinstance(apps, list):
            return {}, None
    except HTTPError as error:
        if error.code not in (401, 403):
            return {}, None
        # With Craft sign-in required, status.json is private but readiness is public.
        private_status = True
        apps = [{'id': row['id'], 'url': row['id'] + '/', 'enabled': True,
                 'state': 'ready', 'active': ''} for row in CRAFT_CATALOG]
    except (URLError, OSError, ValueError, KeyError, TypeError):
        return {}, None

    known = {app['id'] for app in CRAFT_CATALOG}
    states = {}
    for app in apps:
        if not isinstance(app, dict) or not isinstance(app.get('id'), str) or app['id'] not in known:
            continue
        entry = app.get('url')
        version = app.get('active')
        if (app.get('enabled') is not True or app.get('state') != 'ready'
                or not isinstance(version, str) or (not private_status and not version.strip())
                or not isinstance(entry, str) or not re.fullmatch(r'/?[a-zA-Z0-9_-]+/', entry)):
            continue
        path = '/' + entry.lstrip('/')
        state = {'href': public + path, 'version': version, 'update': app.get('update_available') is True}
        if app['id'] == 'pdfcraft' and path == '/pdfcraft/' and config.get('CRAFT_SHARE_DIR'):
            state['hosted'] = f'{public}/yfs-pdfcraft/'
        states[app['id']] = state
    if states:
        # An active release is not enough: the gateway also checks the tool's readiness.
        # Fail closed on timeout, redirect or any non-200 response.
        def ready(key):
            try:
                with build_opener(NoRedirect).open(f'{internal}/readyz/{key}', timeout=0.5) as response:
                    return response.status == 200
            except (URLError, OSError):
                return False

        with ThreadPoolExecutor(max_workers=len(states)) as pool:
            states = {key: states[key] for key, ok in zip(states, pool.map(ready, states)) if ok}
    return states, f'{public}/admin/'


def hub_home(config):
    origin = config.get('YFS_PUBLIC_URL') or request.host_url.rstrip('/')
    return render_template('app_hub.html', craft_apps=CRAFT_CATALOG,
                           yfs_apps=[{**app._asdict(), 'href': origin + url_for('login', next=app.path)}
                                     for app in YFS_APPS],
                           games_enabled=config.get('GAMES_ENABLED', True))


def register_application_status(app, is_logged_in):
    # Coalesce arrivals from multiple tabs. Only one request waits on the optional runtime;
    # concurrent requests reuse fresh results or fail closed during a refresh.
    refresh_lock = Lock()
    snapshot = ({}, None)
    expires = 0

    def snapshot_state():
        nonlocal snapshot, expires
        if monotonic() < expires:
            return snapshot
        if not refresh_lock.acquire(blocking=False):
            return {}, None
        try:
            snapshot = craft_state(app.config)
            expires = monotonic() + 2
            return snapshot
        finally:
            refresh_lock.release()

    @app.get('/app-hub/state')
    def hub_state():
        craft, admin = snapshot_state()
        response = jsonify(craft=craft, admin=admin, games=app.config.get('GAMES_ENABLED', True))
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/api/applications')
    def application_status():
        if not is_logged_in():
            abort(401)
        craft, _ = snapshot_state()
        apps = [{'id': row['id'], 'href': None, **craft.get(row['id'], {})} for row in CRAFT_CATALOG]
        return jsonify(refreshing=False, applications=apps)
