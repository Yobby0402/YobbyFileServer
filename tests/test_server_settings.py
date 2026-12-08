from pathlib import Path
from re import search

from flask import Flask

from yobboy_file_server import routes


def test_admin_can_disable_and_restore_game_and_cad_access(tmp_path):
    base = Path(__file__).resolve().parents[1]
    app = Flask(__name__, template_folder=str(base / 'templates'), static_folder=str(base / 'static'))
    app.config.update(TESTING=True, SECRET_KEY='test', ADMIN_PASSWORD='separate-admin',
                      ROOT_DIR=str(tmp_path), DATA_DIR=str(tmp_path / 'data'), YFS_PRODUCTION=True, TODO_SPEECH_SERVICE_URL='http://speech:8899/transcribe')
    routes.init_app(app)
    client = app.test_client()
    assert client.get('/server-settings').status_code == 302
    with client.session_transaction() as session:
        session['logged_in'] = True
    assert client.get('/server-settings').status_code == 403
    update = {'admin_password': 'separate-admin', 'upload': '8'}
    assert client.post('/server-settings', data=update).status_code == 400
    assert client.post('/server-settings', data={**update, 'action': 'unlock'}).status_code == 302
    page = client.get('/server-settings')
    csrf = search(rb'name="csrf" value="([^"]+)"', page.data)[1].decode()
    payload = {'action': 'save', 'csrf': csrf, 'upload': '8'}
    assert client.post('/server-settings', data=payload).status_code == 302
    assert client.get('/mcp').status_code == 404
    assert client.get('/api/games/manifest').status_code == 503
    assert client.get('/api/cad/library').status_code == 503
    assert b'href="/cad/"' not in client.get('/').data
    assert client.post('/server-settings', data={**payload, 'games': 'on', 'cad': 'on'}).status_code == 302
    assert client.get('/api/games/manifest').status_code == 200
    assert client.get('/api/cad/library').status_code == 200

    assert b'data-craft="photocraft" aria-disabled="true"' in client.get('/').data
    assert all(app['href'] is None for app in client.get('/api/applications').json['applications'])
    assert client.get('/logout').status_code == 302
    with client.session_transaction() as session:
        session['logged_in'] = True
    assert client.get('/server-settings').status_code == 403
