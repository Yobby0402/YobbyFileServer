from pathlib import Path
from re import search

from flask import Flask

from yobboy_file_server import routes


def test_admin_can_disable_and_restore_pcb_assembly_access(tmp_path):
    base = Path(__file__).resolve().parents[1]

    def build():
        app = Flask(__name__, template_folder=str(base / 'templates'), static_folder=str(base / 'static'))
        app.config.update(TESTING=True, SECRET_KEY='test', ADMIN_PASSWORD='separate-admin',
                          ROOT_DIR=str(tmp_path), DATA_DIR=str(tmp_path / 'data'), YFS_PRODUCTION=True,
                          TODO_SPEECH_SERVICE_URL='http://speech:8899/transcribe')
        routes.init_app(app)
        return app

    client = build().test_client()
    with client.session_transaction() as session:
        session['logged_in'] = True
    assert client.post('/server-settings', data={'admin_password': 'separate-admin', 'action': 'unlock'}).status_code == 302
    page = client.get('/server-settings')
    csrf = search(rb'name="csrf" value="([^"]+)"', page.data)[1].decode()
    base_payload = {'action': 'save', 'csrf': csrf, 'upload': '8', 'games': 'on', 'cad': 'on'}

    # 默认开启：入口可达，卡片可用
    assert client.get('/pcb-assembly').status_code == 200
    assert b'"pcb":true' in client.get('/app-hub/state').data

    disabled = client.post('/server-settings', data={**base_payload, 'pcb': ''})
    assert disabled.status_code == 302
    assert client.get('/pcb-assembly').status_code == 503
    assert client.post('/api/pcb-assembly/sessions').status_code == 503
    assert b'"pcb":false' in client.get('/app-hub/state').data

    # 重建应用实例验证持久化（模拟重启）
    restarted = build().test_client()
    with restarted.session_transaction() as session:
        session['logged_in'] = True
    assert restarted.get('/pcb-assembly').status_code == 503

    # 重新开启恢复
    assert client.post('/server-settings', data={**base_payload, 'pcb': 'on'}).status_code == 302
    assert client.get('/pcb-assembly').status_code == 200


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

    assert b'data-id="photocraft" data-group="Craft"' in client.get('/').data
    assert all(app['href'] is None for app in client.get('/api/applications').json['applications'])
    assert client.get('/logout').status_code == 302
    with client.session_transaction() as session:
        session['logged_in'] = True
    assert client.get('/server-settings').status_code == 403
