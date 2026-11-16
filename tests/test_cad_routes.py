from pathlib import Path

import pytest
from flask import Flask

from yobboy_file_server import routes


@pytest.fixture()
def client(tmp_path):
    project = Path(__file__).resolve().parents[1]
    app = Flask(__name__, template_folder=str(project / 'templates'),
                static_folder=str(project / 'static'))
    app.config.update(TESTING=True, SECRET_KEY='cad-test', ROOT_DIR=str(tmp_path),
                      DATA_DIR=str(tmp_path / 'data'),
                      TODO_SPEECH_SERVICE_URL='http://127.0.0.1:8765')
    routes.init_app(app)
    client = app.test_client()
    with client.session_transaction() as session:
        session['logged_in'] = True
    return client


def test_new_design_is_saved_and_read_back_through_file_api(client):
    library = client.get('/api/cad/library').get_json()['library']
    saved = client.put('/api/cad/file?path=bracket.sc', data=b'CAD design bytes', headers={
        'X-CAD-Library': library, 'X-CAD-Version': 'new',
        'Content-Type': 'application/octet-stream',
    })
    assert saved.status_code == 201
    opened = client.get('/api/cad/file?path=bracket.sc')
    assert opened.status_code == 200
    assert opened.data == b'CAD design bytes'
    assert opened.headers['X-CAD-Version'] == saved.get_json()['version']


def test_stale_editor_and_create_cannot_overwrite_a_saved_design(client):
    library = client.get('/api/cad/library').get_json()['library']
    headers = {'X-CAD-Library': library, 'X-CAD-Version': 'new'}
    first = client.put('/api/cad/file?path=part.sc', data=b'first', headers=headers)
    assert client.put('/api/cad/file?path=part.sc', data=b'collision', headers=headers).status_code == 409
    headers['X-CAD-Version'] = first.get_json()['version']
    assert client.put('/api/cad/file?path=part.sc', data=b'second', headers=headers).status_code == 200
    assert client.put('/api/cad/file?path=part.sc', data=b'stale', headers=headers).status_code == 409
    assert client.get('/api/cad/file?path=part.sc').data == b'second'


@pytest.mark.parametrize('path', ['../outside.sc', '/absolute.sc', 'C:/outside.sc',
                                  'folder/../../bad.sc', 'part.sc:stream', 'NUL.sc', 'part.sc.'])
def test_file_api_refuses_paths_outside_ordinary_library_files(client, path):
    library = client.get('/api/cad/library').get_json()['library']
    response = client.put('/api/cad/file', query_string={'path': path}, data=b'design',
                          headers={'X-CAD-Library': library, 'X-CAD-Version': 'new'})
    assert response.status_code == 400


def test_share_session_cannot_read_or_write_cad_files(client):
    with client.session_transaction() as session:
        session.clear()
        session['share_verified_example'] = True
    for method, url in [('get', '/api/cad/library'), ('get', '/api/cad/file?path=a.sc'),
                        ('put', '/api/cad/file?path=a.sc')]:
        assert getattr(client, method)(url).status_code == 401


def test_root_switch_and_deleted_file_refuse_old_save(client, tmp_path):
    library = client.get('/api/cad/library').get_json()['library']
    first = client.put('/api/cad/file?path=a.sc', data=b'first',
                       headers={'X-CAD-Library': library, 'X-CAD-Version': 'new'})
    headers = {'X-CAD-Library': library, 'X-CAD-Version': first.get_json()['version']}
    (tmp_path / 'a.sc').unlink()
    assert client.put('/api/cad/file?path=a.sc', data=b'old edit', headers=headers).status_code == 409
    other = tmp_path / 'other'
    other.mkdir()
    client.application.config['ROOT_DIR'] = str(other)
    assert client.put('/api/cad/file?path=a.sc', data=b'old edit', headers=headers).status_code == 409
    assert client.get('/api/cad/file?path=a.sc').status_code == 404


def test_step_source_cannot_be_overwritten_and_cross_site_writes_are_refused(client, tmp_path):
    (tmp_path / 'part.step').write_bytes(b'ISO-10303-21;')
    source = client.get('/api/cad/file?path=part.step')
    headers = {'X-CAD-Library': source.headers['X-CAD-Library'],
               'X-CAD-Version': source.headers['X-CAD-Version']}
    assert client.put('/api/cad/file?path=part.step', data=b'new', headers=headers).status_code == 400
    headers['Origin'] = 'https://attacker.example'
    assert client.put('/api/cad/file?path=part.sc', data=b'new', headers=headers).status_code == 403
    assert client.get('/api/cad/file?path=part.step').data == b'ISO-10303-21;'


def test_save_failure_preserves_the_previous_file(client, monkeypatch):
    library = client.get('/api/cad/library').get_json()['library']
    first = client.put('/api/cad/file?path=a.sc', data=b'first',
                       headers={'X-CAD-Library': library, 'X-CAD-Version': 'new'})
    def disk_error(*args):
        raise PermissionError('disk unavailable')
    monkeypatch.setattr('os.replace', disk_error)
    result = client.put('/api/cad/file?path=a.sc', data=b'new', headers={
        'X-CAD-Library': library, 'X-CAD-Version': first.get_json()['version'],
    })
    assert result.status_code == 500
    assert client.get('/api/cad/file?path=a.sc').data == b'first'


def test_directory_picker_lists_only_directories_inside_library(client, tmp_path):
    (tmp_path / '零件').mkdir()
    (tmp_path / '零件' / 'readme.txt').write_text('text')
    result = client.get('/api/cad/library?path=零件')
    assert result.status_code == 200
    assert result.get_json()['directories'] == []
    assert '零件' in client.get('/api/cad/library').get_json()['directories']


def test_editor_requires_site_login_and_reports_missing_runtime(client, tmp_path):
    with client.session_transaction() as session:
        session.clear()
    assert client.get('/cad/').status_code == 302
    with client.session_transaction() as session:
        session['logged_in'] = True
    client.application.static_folder = str(tmp_path / 'missing')
    response = client.get('/cad/')
    assert response.status_code == 503
    assert 'SolidCraft' in response.text


@pytest.mark.parametrize('origin', ['http://[', 'https://localhost', 'null'])
def test_invalid_or_different_origin_is_refused(client, origin):
    assert client.put('/api/cad/file?path=a.sc', headers={'Origin': origin}).status_code == 403


def test_concurrent_editors_cannot_both_replace_the_same_version(client):
    from concurrent.futures import ThreadPoolExecutor

    library = client.get('/api/cad/library').get_json()['library']
    first = client.put('/api/cad/file?path=race.sc', data=b'initial',
                       headers={'X-CAD-Library': library, 'X-CAD-Version': 'new'})
    headers = {'X-CAD-Library': library, 'X-CAD-Version': first.get_json()['version']}
    def write(value):
        with client.application.test_client() as other:
            with other.session_transaction() as session:
                session['logged_in'] = True
            return other.put('/api/cad/file?path=race.sc', data=value, headers=headers).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(write, [b'first edit', b'second edit']))
    assert sorted(outcomes) == [200, 409]
    assert client.get('/api/cad/file?path=race.sc').data in [b'first edit', b'second edit']


def test_symlink_outside_library_is_not_read_or_written(client, tmp_path):
    outside = tmp_path.parent / 'outside-library.sc'
    outside.write_bytes(b'private')
    try:
        (tmp_path / 'link.sc').symlink_to(outside)
    except OSError:
        pytest.skip('Creating symlinks is not permitted on this host')
    assert client.get('/api/cad/file?path=link.sc').status_code == 400
    library = client.get('/api/cad/library').get_json()['library']
    result = client.put('/api/cad/file?path=link.sc', data=b'changed',
                        headers={'X-CAD-Library': library, 'X-CAD-Version': 'new'})
    assert result.status_code == 400
    assert outside.read_bytes() == b'private'
