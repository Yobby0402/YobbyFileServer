"""The external design endpoint and the desktop operator share only a private store."""
import base64
import hashlib
import secrets
import re
import json
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from flask import Flask

from yobboy_file_server.external_mcp import register_external_mcp
from yobboy_file_server.external_mcp.access import Access


@pytest.fixture
def site(tmp_path):
    files = tmp_path / 'library'
    files.mkdir()
    (files / 'designs').mkdir()
    db = tmp_path / 'private' / 'access.db'
    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
    app.config.update(TESTING=True, ROOT_DIR=str(files), EXTERNAL_MCP_DB=str(db))
    register_external_mcp(app)
    return app.test_client(), Access(db), files


def test_disabled_then_discover_oauth_on_same_port(site):
    client, desktop, files = site
    assert client.post('/mcp', json={}).status_code == 404
    desktop.configure(files, files / 'designs', True)
    reply = client.post('/mcp', json={})
    assert reply.status_code == 401
    assert 'resource_metadata=' in reply.headers['WWW-Authenticate']
    info = client.get('/.well-known/oauth-protected-resource/mcp').json
    assert info['resource'] == 'http://localhost/mcp'
    auth = client.get('/.well-known/oauth-authorization-server').json
    assert auth['code_challenge_methods_supported'] == ['S256']
    assert auth['token_endpoint'].startswith('http://localhost/')

CALLBACK = 'http://127.0.0.1:62222/callback'


def application(client, desktop, files, *, folder=None, resource='http://localhost/mcp'):
    desktop.configure(files, folder or files / 'designs', True)
    reg = client.post('/mcp/oauth/register', json={'client_name': 'Test Codex', 'redirect_uris': [CALLBACK],
                                                  'token_endpoint_auth_method': 'none'})
    assert reg.status_code == 201, reg.data
    cid = reg.json['client_id']
    proof = secrets.token_urlsafe(40)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).decode().rstrip('=')
    query = dict(response_type='code', state='client-state', client_id=cid, redirect_uri=CALLBACK,
                 code_challenge=challenge, code_challenge_method='S256', resource=resource)
    uri = '/mcp/oauth/authorize?' + urlencode(query)
    return cid, proof, uri


def pair(client, desktop, files, *, folder=None, resource='http://localhost/mcp'):
    cid, proof, uri = application(client, desktop, files, folder=folder, resource=resource)
    assert client.get(uri).status_code == 200
    assert client.get(uri).status_code == 200
    pending = desktop.pending()
    assert len(pending) == 1 and pending[0]['name'] == 'Test Codex'
    desktop.decide(pending[0]['id'], True)
    returned = parse_qs(urlsplit(client.get(uri).location).query)
    assert returned['state'] == ['client-state']
    form = dict(grant_type='authorization_code', client_id=cid, code=returned['code'][0], redirect_uri=CALLBACK,
                code_verifier=proof, resource=resource)
    tokens = client.post('/mcp/oauth/token', data=form)
    assert tokens.status_code == 200, tokens.data
    assert client.post('/mcp/oauth/token', data=form).status_code == 400
    return cid, tokens.json


def rpc(client, token, method='initialize', **params):
    return client.post('/mcp', headers={'Authorization': 'Bearer ' + token}, json={
        'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})


def test_pair_once_reconnect_pause_revoke(site):
    client, desktop, files = site
    cid, tokens = pair(*site)
    other_desktop = Access(desktop.path)
    assert other_desktop.clients()[0]['id'] == cid
    assert rpc(client, tokens['access_token']).json['result']['capabilities']['tools'] == {}
    other_desktop.configure(files, files / 'designs', False)
    assert rpc(client, tokens['access_token']).status_code == 404
    other_desktop.configure(files, files / 'designs', True)
    refreshed = client.post('/mcp/oauth/token', data=dict(grant_type='refresh_token', client_id=cid,
                            refresh_token=tokens['refresh_token']))
    assert refreshed.status_code == 200
    assert rpc(client, refreshed.json['access_token']).status_code == 200
    other_desktop.revoke(cid)
    assert rpc(client, refreshed.json['access_token']).status_code == 401

GRAPH = '<mxfile><diagram name="Review"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/><mxCell id="a" parent="1" vertex="1" value="审核"/><mxCell id="b" parent="1" vertex="1" value="修改"/><mxCell id="e" parent="1" edge="1" source="a" target="b"/></root></mxGraphModel></diagram></mxfile>'


def call(client, token, name, **arguments):
    result = rpc(client, token, 'tools/call', name=name, arguments=arguments)
    assert result.status_code == 200, result.data
    return result.json['result']


def test_drawing_can_be_reopened_and_modified_only_in_approved_folder(site):
    client, desktop, root = site
    _, tokens = pair(*site)
    token = tokens['access_token']
    (root / 'designs' / 'parts').mkdir()
    (root / 'designs' / 'private.txt').write_text('unrelated')
    (root / 'other.drawio').write_text(GRAPH, encoding='utf8')
    path = 'parts/审核.drawio'
    write = lambda version, xml: call(client, token, 'drawio_save', path=path, version=version, xml=xml)
    first = write('new', GRAPH)['structuredContent']
    assert first['version'] != 'new'
    assert write('new', GRAPH)['isError']
    assert call(client, token, 'design_list')['structuredContent'] == {'directories': ['parts'], 'files': []}
    assert call(client, token, 'design_list', path='parts')['structuredContent']['files'] == ['审核.drawio']
    graph = call(client, token, 'drawio_read', path=path)['structuredContent']
    assert graph['pages'][0]['edges'][0]['target'] == 'b'
    assert graph['pages'][0]['nodes'][0]['value'] == '审核'
    assert not write(graph['version'], GRAPH.replace('修改','退回修改')).get('isError')
    assert write(graph['version'], GRAPH)['isError']
    assert write('new', '<not-a-diagram/>')['isError']
    for other in ('../other.drawio', 'private.txt'):
        assert call(client, token, 'drawio_read', path=other)['isError']
    assert '退回修改' in (root/'designs'/path).read_text(encoding='utf8')

@pytest.mark.skipif(not __import__('os').environ.get('YFS_SOLIDCRAFT_CLI'), reason='set YFS_SOLIDCRAFT_CLI for real engine')
def test_headless_native_design_reopens_and_measures_geometry(site):
    client, _, root = site
    _, tokens = pair(*site)
    def invoke(name, **kwargs):
        return call(client, tokens['access_token'], name, path='part.sc', **kwargs)
    commands = [dict(command='parameters.change', params=dict(name='width', expression='40 mm')),
                dict(command='sketch.create', params=dict(plane='XY', name='outline')),
                dict(command='sketch.line', params=dict(points=[[0, 0], [10, 0], [10, 6], [0, 6]], closed=True)),
                dict(command='sketch.finish', params={}),
                dict(command='solid.extrude', params=dict(distance='width', body_name='Bracket'))]
    first = invoke('cad_apply', version='new', commands=commands)['structuredContent']
    assert first['model']['total']['volume_mm3'] == pytest.approx(2400)
    assert (root/'designs'/'part.sc').read_bytes()[:2] == b'PK'
    saved = invoke('cad_inspect')['structuredContent']
    assert saved['version'] == first['version']
    commands[0]['params']['expression'] = '70 mm'
    changed = invoke('cad_apply', version=saved['version'], commands=commands[:1])['structuredContent']
    assert changed['model']['total']['volume_mm3'] == pytest.approx(4200)
    assert invoke('cad_apply', version=changed['version'], commands=[dict(command='file.open', params={})])['isError']
    assert invoke('cad_inspect')['structuredContent']['version'] == changed['version']

@pytest.mark.parametrize('scenario', ['reject', 'timeout', 'exit', 'directory'])
def test_unapproved_or_changed_scope_never_gets_access(site, scenario, monkeypatch):
    import time
    client, desktop, files = site
    cid, proof, uri = application(*site)
    assert client.get(uri).status_code == 200
    rid = desktop.pending()[0]['id']
    if scenario == 'reject':
        desktop.decide(rid, False)
    elif scenario == 'timeout':
        end = time.time() + 61
        monkeypatch.setattr(time, 'time', lambda: end)
        desktop.decide(rid, True)
    elif scenario == 'exit':
        desktop.dismiss_pending()
    else:
        desktop.configure(files, files, True)
    assert parse_qs(urlsplit(client.get(uri).location).query)['error'] == ['access_denied']
    assert not desktop.pending() and not desktop.clients()


def test_web_and_ai_drawing_saves_never_overwrite_a_newer_version(site):
    from yobboy_file_server import routes
    from pathlib import Path
    client, desktop, files = site
    app = Flask('web', template_folder=str(Path(__file__).resolve().parents[1]/'templates'))
    app.config.update(TESTING=True, SECRET_KEY='test', ROOT_DIR=str(files), DATA_DIR=str(files.parent/'data'), EXTERNAL_MCP_DB=str(desktop.path), TODO_SPEECH_SERVICE_URL='http://127.0.0.1:8765')
    routes.init_app(app)
    web = app.test_client()
    with web.session_transaction() as session:
        session['logged_in'] = True
    _, words = pair(*site)
    token = words['access_token']
    save = lambda v, text: call(client, token,'drawio_save',path='a.drawio',version=v,xml=text)
    first = save('new', GRAPH)['structuredContent']['version']
    page = web.get('/drawio_main?filepath=designs/a.drawio')
    assert first in page.text
    def web_save(v, xml):
        return web.post('/drawio_save', json=dict(filepath='designs/a.drawio', content=xml, version=v,
                    library=json.loads(re.search(r'const libraryId = (.*?);', page.text)[1])))
    newer = web_save(first, GRAPH.replace('修改','网页先改')).json['version']
    assert save(first, GRAPH)['isError']
    last = save(newer, GRAPH.replace('修改','AI先改'))['structuredContent']['version']
    assert web_save(newer, GRAPH).status_code == 409
    assert web_save('new', GRAPH).status_code == 409
    assert last in web.get('/drawio_main?filepath=designs/a.drawio').text
    assert 'AI先改' in (files/'designs/a.drawio').read_text(encoding='utf8')
    desktop.configure(files, files/'designs', False)
    assert web_save(last, GRAPH).status_code == 200
    assert rpc(client, token).status_code == 404


def test_native_operator_sees_source_and_can_approve_or_close(site, monkeypatch):
    import os
    monkeypatch.setenv('QT_QPA_PLATFORM', 'windows' if os.name == 'nt' else 'offscreen')
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from yobboy_file_server.external_mcp.desktop import ApprovalWatcher
    from PyQt5.QtCore import Qt
    real_open = QMessageBox.open
    def hidden_open(box):
        box.setAttribute(Qt.WA_DontShowOnScreen)
        real_open(box)
    monkeypatch.setattr(QMessageBox, 'open', hidden_open)
    app = QApplication.instance() or QApplication([])
    client, desktop, files = site
    watcher = ApprovalWatcher(desktop, None)
    _, _, uri = application(*site)
    client.get(uri)
    watcher.poll()
    box = next(w for w in app.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())
    assert all(text in box.text() for text in ('Test Codex', '127.0.0.1', str(files/'designs'), '保存'))
    box.close()
    app.processEvents()
    assert 'error=access_denied' in client.get(uri).location
    _, _, uri = application(*site)
    client.get(uri)
    watcher.poll()
    box = next(w for w in app.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())
    box.button(QMessageBox.Yes).click()
    app.processEvents()
    assert 'code=' in client.get(uri).location
    watcher.stop()


@pytest.mark.parametrize('action', ['pause-resume', 'revoke', 'change-directory'])
def test_authorization_lost_between_modeling_and_commit_discards_the_result(site, monkeypatch, action):
    import json
    import subprocess
    import sys
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from zipfile import ZipFile

    client, desktop, files = site
    cid, tokens = pair(*site)
    started, finish = threading.Event(), threading.Event()
    def busy_external_cli(argv, *, cwd, **kwargs):
        started.set()
        assert finish.wait(5)
        with ZipFile(Path(cwd)/'result.sc', 'w') as z:
            z.writestr('document.json', json.dumps({'format': 'solidcraft/test', 'features': []}))
        (Path(cwd)/'model.json').write_text('{}')
    monkeypatch.setenv('YFS_SOLIDCRAFT_CLI', sys.executable)
    monkeypatch.setattr(subprocess, 'run', busy_external_cli)
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(rpc, client, tokens['access_token'], 'tools/call', name='cad_apply',
                           arguments=dict(path='pending.sc', version='new', commands=[{'command': 'sketch.finish', 'params': {}}]))
        assert started.wait(3)
        if action == 'pause-resume':
            desktop.configure(files, files/'designs', False)
            desktop.configure(files, files/'designs', True)
        elif action == 'revoke':
            desktop.revoke(cid)
        else:
            desktop.configure(files, files, True)
        finish.set()
        assert task.result(timeout=8).status_code == 401
    assert not list(files.rglob('pending.sc'))


def test_replacement_directory_requires_new_consent_and_foreign_origin_is_denied(site):
    client, desktop, files = site
    _, tokens = pair(*site)
    assert client.post('/mcp', headers={'Origin': 'https://not-the-server.invalid'}).status_code == 403
    desktop.configure(files, files, True)
    assert rpc(client, tokens['access_token']).status_code == 401
    desktop.configure(files, files/'designs', True)
    assert rpc(client, tokens['access_token']).status_code == 401
    assert desktop.clients() == []


def test_oauth_rejects_bad_proof_and_unrelated_client(site):
    client, desktop, _ = site
    cid, proof, uri = application(*site)
    client.get(uri); desktop.decide(desktop.pending()[0]['id'], True)
    code = parse_qs(urlsplit(client.get(uri).location).query)['code'][0]
    form = dict(grant_type='authorization_code', client_id=cid, code=code, redirect_uri=CALLBACK, code_verifier=proof)
    for delta in ({'code_verifier': 'A'*43}, {'client_id': 'another'}, {'redirect_uri': CALLBACK+'/other'}, {'resource': 'http://localhost/other'}):
        assert client.post('/mcp/oauth/token', data={**form, **delta}).status_code == 400
    assert client.post('/mcp/oauth/token', data=form).status_code == 200


def test_desktop_panel_changes_live_access_without_restarting_http(site, monkeypatch):
    import os
    monkeypatch.setenv('QT_QPA_PLATFORM', 'windows' if os.name == 'nt' else 'offscreen')
    from PyQt5.QtWidgets import QApplication, QFileDialog
    from yobboy_file_server.external_mcp.desktop import AccessPanel
    client, desktop, files = site
    app = QApplication.instance() or QApplication([])
    panel = AccessPanel(desktop, files, ['http://localhost/mcp'])
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(files/'designs'))
    panel.choose()
    assert not panel.enabled.isChecked()
    panel.enabled.click()
    assert client.post('/mcp', json={}).status_code == 401
    panel.enabled.click()
    assert client.post('/mcp', json={}).status_code == 404
    panel.close()


def test_authorized_directory_excludes_file_aliases(site):
    import os
    client, _, files = site
    _, tokens = pair(*site)
    inside = files/'designs'
    original = files/'original.drawio'
    original.write_text(GRAPH, encoding='utf8')
    os.link(original, inside/'alias.drawio')
    token = tokens['access_token']
    assert call(client, token, 'design_list')['structuredContent']['files'] == []
    assert call(client, token, 'drawio_read', path='alias.drawio')['isError']
    assert call(client, token, 'drawio_save', path='alias.drawio', version='new', xml=GRAPH)['isError']
    assert original.read_text(encoding='utf8') == GRAPH


@pytest.mark.skipif(not __import__('os').environ.get('YFS_SOLIDCRAFT_CLI'), reason='set YFS_SOLIDCRAFT_CLI for real engine')
def test_web_and_headless_cad_share_versions_in_both_orders(site):
    from yobboy_file_server.cad_routes import register_cad_routes
    client, db, files = site
    app = Flask('cad-web')
    app.config.update(ROOT_DIR=str(files), TESTING=True)
    register_cad_routes(app, lambda: True)
    web = app.test_client()
    _, tokens = pair(*site)
    token = tokens['access_token']
    path = 'plate.sc'
    def edit(version):
        return call(client, token, 'cad_apply', path=path, version=version,
                    commands=[{'command': 'solid.box', 'params': {'length': 20, 'width': 10, 'height': 4}}])
    a = edit('new')['structuredContent']
    assert a['model']['total']['volume_mm3'] == pytest.approx(800)
    url = '/api/cad/file?path=designs/plate.sc'
    old = web.get(url)
    headers = {'X-CAD-Library': old.headers['X-CAD-Library'], 'X-CAD-Version': old.headers['X-CAD-Version']}
    first_web = web.put(url, data=old.data, headers=headers)
    assert first_web.status_code == 200
    assert edit(a['version'])['isError']
    later = edit(first_web.json['version'])['structuredContent']
    headers['X-CAD-Version'] = first_web.json['version']
    assert web.put(url, data=old.data, headers=headers).status_code == 409
    assert web.get(url).headers['X-CAD-Version'] == later['version']


def test_pause_cancels_an_authenticated_request_still_receiving_its_body(site):
    from concurrent.futures import ThreadPoolExecutor
    from io import BytesIO
    import json
    import threading
    client, desktop, root = site
    _, tokens = pair(*site)
    reading, finish = threading.Event(), threading.Event()
    class SlowBody(BytesIO):
        def readinto(self, target):
            reading.set()
            assert finish.wait(5)
            return super().readinto(target)
    body = json.dumps(dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name='drawio_save',
                      arguments=dict(path='slow.drawio', version='new', xml=GRAPH)))).encode()
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(client.open, '/mcp', method='POST', input_stream=SlowBody(body),
                           content_type='application/json', headers={'Authorization': 'Bearer '+tokens['access_token']})
        assert reading.wait(3)
        desktop.configure(root, root/'designs', False)
        desktop.configure(root, root/'designs', True)
        finish.set()
        assert task.result().status_code == 401
    assert not (root/'designs/slow.drawio').exists()


def test_approval_can_be_revoked_before_first_code_exchange(site):
    client, operator, _ = site
    cid, _, url = application(*site)
    client.get(url)
    operator.decide(operator.pending()[0]['id'], True)
    assert [c['id'] for c in operator.clients()] == [cid]
    operator.revoke(cid)
    assert 'access_denied' in client.get(url).location


def test_new_directory_at_old_location_does_not_inherit_consent(site):
    client, operator, root = site
    _, tokens = pair(*site)
    folder = root/'designs'
    folder.rename(root/'previous-designs')
    folder.mkdir()
    assert rpc(client, tokens['access_token']).status_code in (401, 404)
    operator.configure(root, folder, True)
    assert rpc(client, tokens['access_token']).status_code == 401
    assert operator.clients() == []


def test_secondary_serial_listener_has_no_mcp_or_oauth(site):
    client, operator, root = site
    operator.configure(root, root/'designs', True)
    client.application.config.update(PORT=4298, SERIAL_HTTPS_PORT=4299, REMOTE_SERIAL_ENABLED=True)
    for path in ('/mcp', '/.well-known/oauth-authorization-server', '/.well-known/oauth-protected-resource/mcp'):
        assert client.get(path, base_url='https://localhost:4299').status_code == 404
    assert client.get('/mcp', base_url='http://localhost:4298').status_code == 401


def _browser_writer(root, versions, xml, start, replies):
    """A separate WSGI worker, not a second request on the MCP worker's Python locks."""
    from yobboy_file_server.cad_routes import register_cad_routes
    from yobboy_file_server.drawio_files_web import register_drawio_files
    app = Flask('competing-web-worker')
    app.config.update(ROOT_DIR=str(root), TESTING=True)
    register_cad_routes(app, lambda: True)
    register_drawio_files(app, lambda: True, {'.drawio'})
    web = app.test_client()
    library = web.get('/api/cad/library').json['library']
    for name, version in versions.items():
        start.wait(timeout=20)
        reply = web.post('/drawio_save', json=dict(filepath='designs/'+name, content=xml, library=library, version=version))
        replies.send(reply.status_code)
    replies.close()


def test_simultaneous_web_and_ai_saves_across_processes_have_exactly_one_winner(site):
    import multiprocessing
    client, _, files = site
    _, credentials = pair(*site)
    token = credentials['access_token']
    web_xml, ai_xml = GRAPH.replace('修改', '网页'), GRAPH.replace('修改', 'AI')
    versions = {}
    for n in range(6):  # Both existing files and create-only saves share the commit boundary.
        name = f'race{n}.drawio'
        versions[name] = ('new' if n % 2 else call(client, token, 'drawio_save', path=name,
                            version='new', xml=GRAPH)['structuredContent']['version'])
    ctx = multiprocessing.get_context('spawn')
    start = ctx.Barrier(2)
    rx, tx = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_browser_writer, args=(files, versions, web_xml, start, tx))
    child.start(); tx.close()
    try:
        for name, version in versions.items():
            start.wait(timeout=20)
            ai = call(client, token, 'drawio_save', path=name, version=version, xml=ai_xml)
            assert rx.poll(15)
            web = rx.recv()
            if web == 200:
                assert ai.get('isError') and any(w in ai['content'][0]['text'] for w in ('修改', '变化', '存在', '冲突'))
                winner = web_xml
            else:
                assert web == 409 and not ai.get('isError'), (web, ai)
                winner = ai_xml
            assert (files/'designs'/name).read_text(encoding='utf-8') == winner
    finally:
        rx.close(); child.join(2)
        if child.is_alive():
            child.terminate(); child.join()
    assert child.exitcode == 0


def test_unrecognized_drawio_cells_cannot_replace_a_valid_diagram(site):
    client, _, files = site
    _, grant = pair(*site)
    token = grant['access_token']
    version = call(client, token, 'drawio_save', path='draft.drawio', version='new', xml=GRAPH)['structuredContent']['version']
    invalid = '<mxfile><diagram><mxGraphModel><root><note/></root></mxGraphModel></diagram></mxfile>'
    rejected = call(client, token, 'drawio_save', path='draft.drawio', version=version, xml=invalid)
    assert rejected.get('isError')
    assert (files/'designs/draft.drawio').read_text(encoding='utf8') == GRAPH


def test_revocation_is_specific_to_the_approved_client(site):
    client, desktop, _ = site
    first, a = pair(*site)
    second, b = pair(*site)  # Both registrations have the same self-reported name and IP.
    desktop.revoke(first)
    assert rpc(client, a['access_token']).status_code == 401
    assert call(client, b['access_token'], 'design_list')['structuredContent']['files'] == []
    assert [c['id'] for c in desktop.clients()] == [second]


def test_directory_change_during_token_refresh_clears_approval(site):
    from io import BytesIO
    client, operator, root = site
    cid, tokens = pair(*site)
    folder = root/'designs'

    class ChangeDuringUpload(BytesIO):
        def readinto(self, target):
            if self.tell() == 0:
                folder.rename(root/'old-designs')
                folder.mkdir()
            return super().readinto(target)

    form = urlencode(dict(grant_type='refresh_token', client_id=cid, refresh_token=tokens['refresh_token'])).encode()
    reply = client.open('/mcp/oauth/token', method='POST', input_stream=ChangeDuringUpload(form),
                        content_type='application/x-www-form-urlencoded')
    assert reply.status_code == 401
    assert operator.clients() == []


@pytest.mark.skipif(__import__('os').name != 'nt', reason='Windows create-only rename')
def test_browser_can_create_drawio_without_filesystem_hard_links(site, monkeypatch):
    import os
    from yobboy_file_server.cad_routes import register_cad_routes
    from yobboy_file_server.drawio_files_web import register_drawio_files
    _, _, root = site
    app = Flask('web-no-hard-links')
    app.config.update(ROOT_DIR=str(root), TESTING=True)
    register_cad_routes(app, lambda: True)
    register_drawio_files(app, lambda: True, {'.drawio'})
    web = app.test_client()
    def no_links(*_args):
        raise OSError('Hard links are unavailable on this volume')
    monkeypatch.setattr(os, 'link', no_links)
    first = dict(filepath='a.drawio', version='new', content=GRAPH, library=web.get('/api/cad/library').json['library'])
    assert web.post('/drawio_save', json=first).status_code == 200
    assert web.post('/drawio_save', json={**first, 'content': GRAPH.replace('修改', 'new')}).status_code == 409
    assert (root/'a.drawio').read_text(encoding='utf8') == GRAPH


def test_web_rejects_invalid_drawing_without_losing_the_saved_file(site):
    from yobboy_file_server.cad_routes import register_cad_routes
    from yobboy_file_server.drawio_files_web import register_drawio_files
    _, _, root = site
    app = Flask('web-graph')
    app.config.update(ROOT_DIR=str(root), TESTING=True)
    register_cad_routes(app, lambda: True); register_drawio_files(app, lambda: True, {'.drawio'})
    web = app.test_client()
    form = dict(filepath='a.drawio', content=GRAPH, version='new', library=web.get('/api/cad/library').json['library'])
    first = web.post('/drawio_save', json=form).json['version']
    reply = web.post('/drawio_save', json={**form, 'version': first, 'content': '<notes/>'})
    assert reply.status_code == 400
    assert (root/'a.drawio').read_text(encoding='utf8') == GRAPH


@pytest.mark.parametrize('already_issued', (True, False))
def test_pause_preserves_an_approved_login_until_its_original_expiry(site, already_issued):
    client, operator, root = site
    cid, proof, uri = application(*site)
    client.get(uri); operator.decide(operator.pending()[0]['id'], True)
    def code():
        return parse_qs(urlsplit(client.get(uri).location).query)['code'][0]
    issued = code() if already_issued else None
    operator.configure(root, root/'designs', False)
    assert client.get(uri).status_code == 404
    operator.configure(root, root/'designs', True)
    reply = client.post('/mcp/oauth/token', data=dict(grant_type='authorization_code', client_id=cid,
                        code=issued or code(), redirect_uri=CALLBACK, code_verifier=proof))
    assert reply.status_code == 200 and not operator.pending()


@pytest.mark.parametrize('change_web_port', [False, True])
def test_desktop_save_requests_server_stop_only_if_ordinary_settings_change(site, monkeypatch, change_web_port):
    from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget
    from yobboy_file_server import desktop
    from yobboy_file_server.external_mcp.desktop import AccessPanel
    client, operator, root = site
    qt = QApplication.instance() or QApplication([])
    window = QWidget()
    window.external_access, window.server_scheme, window.is_server_running = operator, 'http', True
    monkeypatch.setattr(desktop, 'read_runtime_settings', lambda: dict(ROOT_DIR=str(root), DATA_DIR=str(root),
                        LOG_DIR=str(root), PASSWORD='123456', ADMIN_PASSWORD='admin', TODO_SPEECH_ENABLED=False))
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_: str(root/'designs'))
    questions = []
    monkeypatch.setattr(QMessageBox, 'question', lambda _, title, *args: questions.append(title) or QMessageBox.No)
    def operate(dialog):
        panel = dialog.findChild(AccessPanel)
        panel.choose(); panel.enabled.click()
        if change_web_port:
            dialog.port_edit.setText('5102')
        dialog.accept()
        assert dialog.result() == dialog.Accepted
        return dialog.result()
    monkeypatch.setattr(desktop.SettingsDialog, 'exec_', operate)
    desktop.MainWindow.open_settings(window)
    assert client.post('/mcp', json={}).status_code == 401
    assert questions == (['停止服务器'] if change_web_port else [])
    window.close()


def test_docker_drawio_scope_respects_file_library_policy(tmp_path):
    root = tmp_path / 'library'
    root.mkdir()
    (root / 'Private').mkdir()
    (root / 'Private' / 'blocked.drawio').write_text(GRAPH, encoding='utf-8')
    (root / 'allowed').mkdir()
    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
    app.config.update(ROOT_DIR=str(root), DATA_DIR=str(tmp_path / 'data'), YFS_PRODUCTION=True,
                      FILE_LIBRARY_POLICY={'id': 'test-library', 'exclude': {'Private': 'directory'}, 'root_writable': True})
    register_external_mcp(app)
    store = Access(tmp_path / 'data' / 'design-mcp' / 'access.db')
    store.configure(root, root, True)
    assert app.test_client().get('/mcp', base_url='https://localhost').status_code == 401
    assert app.test_client().get('/mcp').status_code == 403
    # Use HTTPS for all OAuth and MCP requests, including the audience.
    from flask.testing import FlaskClient

    class TLSClient(FlaskClient):
        def open(self, *args, **kwargs):
            kwargs.setdefault('base_url', 'https://localhost')
            return super().open(*args, **kwargs)

    app.test_client_class = TLSClient
    client = app.test_client()
    _, tokens = pair(client, store, root, folder=root, resource='https://localhost/mcp')
    token = tokens['access_token']
    assert call(client, token, 'design_list')['structuredContent']['directories'] == ['allowed']
    assert call(client, token, 'drawio_read', path='Private/blocked.drawio')['isError']
    assert call(client, token, 'drawio_save', path='Private/new.drawio', version='new', xml=GRAPH)['isError']
    assert not (root / 'Private' / 'new.drawio').exists()
    saved = call(client, token, 'drawio_save', path='allowed/new.drawio', version='new', xml=GRAPH)
    assert call(client, token, 'drawio_read', path='allowed/new.drawio')['structuredContent']['version'] == saved['structuredContent']['version']
    assert {tool['name'] for tool in rpc(client, token, 'tools/list').json['result']['tools']} == {'design_list', 'drawio_read', 'drawio_save'}
