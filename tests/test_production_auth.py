from configparser import ConfigParser

import pytest

from yobboy_file_server import main


@pytest.fixture()
def start_production(tmp_path, monkeypatch):
    config_path = tmp_path / 'config.ini'
    monkeypatch.setattr(main, 'get_config_path', lambda: str(config_path))
    monkeypatch.setenv('YFS_PRODUCTION', '1')
    monkeypatch.setenv('YFS_SECRET_KEY', 'x' * 32)
    monkeypatch.delenv('YFS_ALLOW_LEGACY_LAN_PASSWORDS', raising=False)

    def start(credentials):
        if credentials is not None:
            config = ConfigParser()
            config['settings'] = {'root_dir': str(tmp_path), 'data_dir': str(tmp_path / 'data'),
                                  'log_dir': str(tmp_path / 'logs'), **credentials}
            config['speech'] = {'enabled': 'false', 'service_url': 'http://speech:8899/transcribe'}
            with config_path.open('w', encoding='utf-8') as stream:
                config.write(stream)
        return main.create_app().test_client()

    return start


def test_opted_in_production_accepts_legacy_credentials(start_production, monkeypatch):
    monkeypatch.setenv('YFS_ALLOW_LEGACY_LAN_PASSWORDS', '1')
    client = start_production({'password': 'site42', 'admin_password': 'mgr042'})
    assert client.get('/healthz').status_code == 200

    origin = 'https://yfs.test'
    assert client.get('/server-settings', base_url=origin).status_code == 302
    login = '/login'
    assert client.post(login, base_url=origin, data={'password': 'wrong1'}).status_code == 401
    assert client.post(login, base_url=origin, data={'password': 'mgr042'}).status_code == 401
    response = client.post(login, base_url=origin, data={'password': 'site42'})
    assert response.status_code == 200
    assert 'Secure' in response.headers['Set-Cookie']
    assert client.get('/', base_url=origin).status_code == 200
    assert client.get('/server-settings', base_url=origin).status_code == 403
    assert client.post('/server-settings', base_url=origin, data={'action': 'save'}).status_code == 403
    for password in ('site42', 'wrong1'):
        response = client.post('/server-settings', base_url=origin,
                               data={'action': 'unlock', 'admin_password': password})
        assert response.status_code == 403
    unlock = {'action': 'unlock', 'admin_password': 'mgr042'}
    assert client.post('/server-settings', base_url=origin, data=unlock,
                       headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
    assert client.post('/server-settings', base_url=origin, data=unlock).status_code == 302
    assert client.get('/server-settings', base_url=origin).status_code == 200
    assert client.get('/logout', base_url=origin).status_code == 302
    assert client.get('/server-settings', base_url=origin).status_code == 302


def test_default_production_starts_with_compliant_credentials(start_production):
    client = start_production({'password': 'site42', 'admin_password': 'test-admin-policy'})
    assert client.get('/healthz').status_code == 200


@pytest.mark.parametrize('flag', [None, '0', 'true'])
def test_default_production_rejects_short_admin_password(start_production, monkeypatch, flag):
    if flag is not None:
        monkeypatch.setenv('YFS_ALLOW_LEGACY_LAN_PASSWORDS', flag)
    with pytest.raises(RuntimeError, match='at least 12 characters'):
        start_production({'password': 'site42', 'admin_password': 'mgr042'})


@pytest.mark.parametrize('credentials', [
    None,
    {},
    {'admin_password': 'mgr042'},
    {'password': 'site42'},
    {'password': 'site42', 'admin_password': ''},
    {'password': 'site42', 'admin_password': 'site42'},
    {'password': 'short', 'admin_password': 'mgr042'},
    {'password': 'abc\nde', 'admin_password': 'mgr042'},
    {'password': 'abcde\U0001f642', 'admin_password': 'mgr042'},
    {'password': 'site42', 'admin_password': 'mgr\n042'},
])
def test_opt_in_rejects_missing_or_invalid_credentials(start_production, monkeypatch, credentials):
    monkeypatch.setenv('YFS_ALLOW_LEGACY_LAN_PASSWORDS', '1')
    with pytest.raises(RuntimeError, match='Production requires'):
        start_production(credentials)


def test_opt_in_still_requires_a_production_session_key(start_production, monkeypatch):
    monkeypatch.setenv('YFS_ALLOW_LEGACY_LAN_PASSWORDS', '1')
    monkeypatch.setenv('YFS_SECRET_KEY', 'short')
    with pytest.raises(RuntimeError, match='32\\+ character session key'):
        start_production({'password': 'site42', 'admin_password': 'mgr042'})
