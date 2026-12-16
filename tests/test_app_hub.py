from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Event, Thread

import pytest
from flask import Flask

from yobboy_file_server import application_status, routes


@pytest.fixture
def hub(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    app = Flask(__name__, template_folder=str(repo / 'templates'), static_folder=str(repo / 'static'))
    app.config.update(TESTING=True, SECRET_KEY='test', ROOT_DIR=str(tmp_path),
                      DATA_DIR=str(tmp_path / 'data'), PASSWORD='ui1234',
                      ADMIN_PASSWORD='different-admin', YFS_PRODUCTION=True,
                      TODO_SPEECH_SERVICE_URL='http://speech:8899/transcribe',
                      YFS_PUBLIC_URL='https://yfs.test:8443', CRAFT_PUBLIC_URL='https://craft.test:8443',
                      CRAFT_SHARE_DIR='Shared/Craft')
    routes.init_app(app)
    return app


@contextmanager
def launcher(apps, signed_in_only=False):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.command, self.path))
            if signed_in_only and self.path == '/status.json':
                self.send_error(401)
                return
            if self.path in ('/readyz/pdfcraft', '/readyz/solidcraft'):
                self.send_response(200)
                self.end_headers()
                return
            if self.path != '/status.json':
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({'apps': apps}).encode())

    class LauncherServer(ThreadingHTTPServer):
        request_queue_size = 32

    with LauncherServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', calls
        finally:
            server.shutdown()
            thread.join()


def test_both_homepages_remain_public_with_the_same_catalog_when_craft_is_offline(hub):
    pages = [hub.test_client().get('/', base_url=origin) for origin in (
        'https://yfs.test:8443', 'https://craft.test:8443')]
    assert all(p.status_code == 200 for p in pages)
    assert pages[0].data == pages[1].data
    assert '文件浏览器' in pages[0].text
    assert 'https://yfs.test:8443/login?next=' in pages[0].text
    assert 'PhotoCraft' in pages[0].text and pages[0].text.count('data-id="solidcraft"') == 1
    assert '/cad/' not in pages[0].text
    assert 'YFS 工作台' not in pages[0].text
    assert '/workbench/' not in pages[0].text
    assert '语音笔记' in pages[0].text
    state = hub.test_client().get('/app-hub/state').json
    assert state == {'craft': {}, 'games': True, 'pcb': True}


def test_hub_offers_pcb_assembly_entry_and_login_resume(hub):
    client = hub.test_client()
    page = client.get('/')
    assert 'data-id="pcb"' in page.text
    assert 'PCB 装配' in page.text
    assert '/login?next=/pcb-assembly' in page.text
    response = client.post('/login', query_string={'next': '/pcb-assembly'},
                           data={'password': 'ui1234'}, headers={'Accept': 'application/json'})
    assert response.json['redirect'] == '/pcb-assembly'
    assert client.get('/pcb-assembly').status_code == 200


def test_public_status_only_links_ready_apps_and_never_opens_a_tool(hub, monkeypatch):
    now = 0
    monkeypatch.setattr(application_status, 'monotonic', lambda: now)
    apps = [dict(id='pdfcraft', url='pdfcraft/', enabled=True, state='ready', active='0.23.2'),
            dict(id='solidcraft', url='solidcraft/', enabled=True, state='ready', active='1.0.0', released='2026-11-18T00:00:00Z'),
            dict(id='photocraft', url='/photocraft/', enabled=False, state='ready', active='1.0.0'),
            dict(id='wordcraft', url='/wordcraft/', enabled=True, state='installing', active=None),
            dict(id='figcraft', url='/figcraft/', enabled=True, state='failed', active=None,
                 error={'message': 'upstream-only diagnostic'}),
            dict(id='deckcraft', url='//outside.test/', enabled=True, state='ready', active='1.0.0'),
            dict(id='vectorcraft', url='vectorcraft/', enabled=True, state='ready', active='1.0.0')]
    with launcher(apps) as (address, calls):
        hub.config['CRAFT_INTERNAL_URL'] = address
        client = hub.test_client()
        response = client.get('/app-hub/state')
        assert response.headers['Cache-Control'] == 'no-store'
        state = response.json
        assert set(state['craft']) == {'pdfcraft', 'solidcraft', 'wordcraft', 'figcraft'}
        assert state['craft']['wordcraft'] == {'state': 'installing'}
        assert state['craft']['figcraft'] == {'state': 'failed'}
        assert state['craft']['pdfcraft']['hosted'] == 'https://craft.test:8443/yfs-pdfcraft/'
        assert state['craft']['solidcraft']['href'] == 'https://craft.test:8443/solidcraft/'
        assert state['craft']['solidcraft']['released'] == '2026-11-18T00:00:00Z'
        assert 'admin' not in state
        assert client.get('/app-hub/state').json == state
        assert calls[0] == ('GET', '/status.json')
        assert sorted(path for _, path in calls[1:]) == [
            '/readyz/pdfcraft', '/readyz/solidcraft', '/readyz/vectorcraft']
    now += 3
    assert client.get('/app-hub/state').json['craft'] == {}


def test_in_flight_refresh_does_not_serve_expired_ready_links(hub, monkeypatch):
    now = 0
    monkeypatch.setattr(application_status, 'monotonic', lambda: now)
    refresh_started = Event()
    finish_refresh = Event()

    def craft_state(_config):
        if now == 0:
            return {'solidcraft': {'href': 'https://craft.test:8443/solidcraft/'}}
        refresh_started.set()
        assert finish_refresh.wait(timeout=5)
        return {}

    monkeypatch.setattr(application_status, 'craft_state', craft_state)

    def get_state():
        return hub.test_client().get('/app-hub/state').json

    assert 'solidcraft' in get_state()['craft']
    now = 3
    with ThreadPoolExecutor(max_workers=1) as pool:
        refresh = pool.submit(get_state)
        try:
            assert refresh_started.wait(timeout=5)
            assert get_state() == {'craft': {}, 'games': True, 'pcb': True}
        finally:
            finish_refresh.set()
        assert refresh.result() == {'craft': {}, 'games': True, 'pcb': True}


def test_signed_in_craft_policy_still_offers_ready_links(hub):
    with launcher([], signed_in_only=True) as (address, calls):
        hub.config['CRAFT_INTERNAL_URL'] = address
        state = hub.test_client().get('/app-hub/state').json
        assert set(state['craft']) == {'pdfcraft', 'solidcraft'}
        assert state['craft']['pdfcraft']['hosted'] == 'https://craft.test:8443/yfs-pdfcraft/'
        assert calls[0] == ('GET', '/status.json')
        assert all(method == 'GET' and path.startswith('/readyz/') for method, path in calls[1:])


def test_hub_login_resumes_only_known_local_destinations(hub):
    client = hub.test_client()
    page = client.get('/login', query_string={'next': '/file_browser'})
    assert '/login?next=/file_browser' in page.text
    response = client.post('/login?next=/file_browser', data={'password': 'ui1234'},
                           headers={'Accept': 'application/json'})
    assert response.json['redirect'] == '/file_browser'
    assert client.get('/login?next=/todo/v2').location == '/todo/v2'
    assert client.get('/file_browser').status_code == 200
    for unsafe in ('//outside.test', 'https://outside.test', '/\\outside.test', '/logout'):
        assert client.post('/login', query_string={'next': unsafe}, data={'password': 'ui1234'},
                           headers={'Accept': 'application/json'}).json['redirect'] == '/'
    assert client.get('/server-settings').status_code == 403
