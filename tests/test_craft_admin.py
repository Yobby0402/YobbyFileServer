import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from re import search
from threading import Thread
from urllib.parse import parse_qs

from flask import Flask
import pytest

from yobboy_file_server import routes


@pytest.fixture
def site(tmp_path):
    root = Path(__file__).resolve().parents[1]
    state = {'enabled': True, 'actions': []}
    service_token = 'synthetic-launcher-token'
    upstream_csrf = 't' * 32

    class Launcher(BaseHTTPRequestHandler):
        def reply(self, status, body=None, headers=()):
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            if body is not None:
                self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            if f'craft_session={service_token}' not in self.headers.get('Cookie', ''):
                self.reply(401)
            elif self.path == '/admin/':
                self.reply(200, headers=[('Set-Cookie', f'craft_csrf={upstream_csrf}; Path=/admin')])
            elif self.path == '/admin/api/status':
                enabled = state['enabled']
                self.reply(200, {'user': 'hidden-service-account', 'status': {'apps': [
                    {'id': 'pdfcraft', 'name': 'PdfCraft', 'enabled': enabled,
                     'state': 'ready' if enabled else 'disabled', 'active': '0.23.2',
                     'installed': ['0.23.2'], 'blocked': ['0.24.0']}
                ]}})
            else:
                self.reply(404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            if self.path == '/auth/login' and parse_qs(body.decode()).get('password') == ['synthetic-upstream-password']:
                self.reply(303, headers=[('Set-Cookie', f'craft_session={service_token}; Path=/'),
                                         ('Location', '../admin/')])
            elif self.path == '/auth/logout':
                self.reply(200)
            elif (f'craft_session={service_token}' in self.headers.get('Cookie', '')
                    and f'craft_csrf={upstream_csrf}' in self.headers.get('Cookie', '')
                    and self.headers.get('X-Craft-CSRF') == upstream_csrf
                    and self.path in ('/admin/api/apps/pdfcraft/disable', '/admin/api/apps/pdfcraft/enable')):
                if state.get('busy'):
                    self.reply(409, {'error': 'busy: enable photocraft'})
                    return
                action = self.path.rsplit('/', 1)[1]
                state['actions'].append(action)
                state['enabled'] = action == 'enable'
                self.reply(202, {'started': True})
            else:
                self.reply(403)

    secret = tmp_path / 'bridge.json'
    secret.write_text(json.dumps({'username': 'hidden-service-account', 'password': 'synthetic-upstream-password'}))
    with ThreadingHTTPServer(('127.0.0.1', 0), Launcher) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            app = Flask(__name__, template_folder=str(root / 'templates'))
            app.config.update(TESTING=True, SECRET_KEY='site-test-key', PASSWORD='yfsA82', ADMIN_PASSWORD='yfs-admin-test',
                              ROOT_DIR=str(tmp_path), DATA_DIR=str(tmp_path / 'data'), YFS_PRODUCTION=True,
                              TODO_SPEECH_SERVICE_URL='http://speech:8899/transcribe',
                              CRAFT_INTERNAL_URL=f'http://127.0.0.1:{server.server_port}',
                              CRAFT_ADMIN_CREDENTIALS_FILE=str(secret), YFS_PUBLIC_URL='https://yfs.test:4298')
            routes.init_app(app)
            yield app, state
        finally:
            server.shutdown()
            thread.join()


def test_craft_management_uses_only_the_yfs_admin_grant(site):
    app, state = site
    client = app.test_client()
    base = 'https://yfs.test:4298'
    panel = '/server-settings/craft'
    action = f'{panel}/pdfcraft'
    assert client.get(panel, base_url=base).status_code == 403
    assert client.post(action, base_url=base, data={'action': 'disable'}).status_code == 403
    client.post('/login', base_url=base, data={'password': 'yfsA82'})
    assert client.get(panel, base_url=base).status_code == 403
    assert client.post(action, base_url=base, data={'action': 'disable'}).status_code == 403
    assert state['actions'] == []

    assert client.post('/server-settings', base_url=base,
                       data={'action': 'unlock', 'admin_password': 'yfs-admin-test'}).status_code == 302
    settings = client.get('/server-settings', base_url=base)
    assert f'href="{panel}"' in settings.text
    management = client.get(panel, base_url=base)
    assert management.status_code == 200
    assert management.headers['Cache-Control'] == 'no-store'
    assert 'PdfCraft' in management.text and '0.23.2' in management.text
    assert '<dt>已阻止</dt><dd>0.24.0</dd>' in management.text
    assert '<option value="0.24.0">' in management.text
    assert not any(x in management.text for x in ('hidden-service-account', 'synthetic-upstream-password',
                                                   'synthetic-launcher-token', '/auth/login'))
    token = search(r'name="csrf" value="([^"]+)"', management.text)[1]
    payload = {'action': 'disable', 'csrf': token}
    assert client.post(action, base_url=base, data={**payload, 'csrf': 'bad'}).status_code == 403
    assert client.post(action, base_url=base, data=payload,
                       headers={'Origin': 'https://yfs.test:4299', 'Sec-Fetch-Site': 'same-site'}).status_code == 403
    assert client.post(action, base_url=base, data={**payload, 'action': 'users'}).status_code == 400
    assert state['actions'] == []
    assert client.post(action, base_url=base, data=payload, headers={'Origin': base}).status_code == 303
    assert client.post(action, base_url=base, data={**payload, 'action': 'enable'},
                       headers={'Origin': base}).status_code == 303
    assert state['actions'] == ['disable', 'enable']

    stale_cookie = client.get_cookie('session', domain='yfs.test').value
    client.get('/logout', base_url=base)
    assert client.get(panel, base_url=base).status_code == 403
    client.set_cookie('session', stale_cookie, domain='yfs.test')
    assert client.post(action, base_url=base, data=payload, headers={'Origin': base}).status_code == 403
    assert state['actions'] == ['disable', 'enable']


def test_craft_management_failure_does_not_lock_out_yfs_settings(site):
    app, _ = site
    app.config['CRAFT_ADMIN_CREDENTIALS_FILE'] = ''
    client = app.test_client()
    client.post('/login', data={'password': 'yfsA82'})
    client.post('/server-settings', data={'action': 'unlock', 'admin_password': 'yfs-admin-test'})
    assert client.get('/server-settings').status_code == 200
    page = client.get('/server-settings/craft')
    assert page.status_code == 503
    assert 'Craft 管理服务不可用' in page.text


def test_craft_management_explains_busy_tool_and_keeps_the_list(site):
    app, state = site
    state['busy'] = True
    client = app.test_client()
    base = 'https://yfs.test:4298'
    panel = '/server-settings/craft'
    client.post('/login', base_url=base, data={'password': 'yfsA82'})
    client.post('/server-settings', base_url=base,
                data={'action': 'unlock', 'admin_password': 'yfs-admin-test'})
    token = search(r'name="csrf" value="([^"]+)"', client.get(panel, base_url=base).text)[1]

    response = client.post(f'{panel}/pdfcraft', base_url=base, headers={'Origin': base},
                           data={'action': 'disable', 'csrf': token})
    assert response.status_code == 409
    assert 'Craft 正在启用 PhotoCraft' in response.text
    assert '<h2>PdfCraft</h2>' in response.text
    assert state['actions'] == []
