from pathlib import Path

import pytest
from flask import Flask

from yobboy_file_server import routes


@pytest.fixture
def library_site(tmp_path):
    project = Path(__file__).resolve().parents[1]
    library = tmp_path / 'library'
    library.mkdir()
    (library / 'guide.txt').write_text('library guide', encoding='utf-8')
    (library / 'diagram.drawio').write_text('<mxfile/>', encoding='utf-8')
    app = Flask(__name__, template_folder=str(project / 'templates'), static_folder=str(project / 'static'))
    app.config.update(TESTING=True, YFS_PRODUCTION=True, SECRET_KEY='isolated-test', ROOT_DIR=str(library),
                      DATA_DIR=str(tmp_path / 'data'), PASSWORD='ui1234',
                      SHARE_DB_PATH=str(tmp_path / 'shares.db'),
                      TODO_SPEECH_SERVICE_URL='http://127.0.0.1:8765')
    routes.init_app(app)
    return app, library


@pytest.mark.parametrize('method,path', [
    ('HEAD', '/download/guide.txt'),
    ('GET', '/preview/guide.txt'),
    ('GET', '/view_file?path=guide.txt'),
    ('GET', '/drawio_embed?filepath=diagram.drawio'),
])
def test_direct_file_reads_require_site_login(library_site, method, path):
    app, _ = library_site
    client = app.test_client()
    assert client.open(path, method=method).status_code in {302, 401, 403}
    client.post('/login', data={'password': 'ui1234'})
    assert client.open(path, method=method).status_code == 200


def test_missing_library_files_do_not_fall_back_to_working_directory(library_site, tmp_path, monkeypatch):
    app, _ = library_site
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'not-in-library.txt').write_text('outside the library', encoding='utf-8')
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    assert client.get('/download/not-in-library.txt').status_code == 404
    assert client.get('/preview/not-in-library.txt').status_code == 404
    assert client.get('/view_file?path=not-in-library.txt').status_code == 404


def enable_selective_library(app, root):
    app.config['FILE_LIBRARY_POLICY'] = {
        'id': 'restored-test-library', 'entries': {'Projects': 'directory', 'guide.txt': 'file'},
    }
    (root / 'Projects').mkdir()


def test_selective_root_lists_only_approved_entries_and_has_no_write_actions(library_site):
    app, root = library_site
    enable_selective_library(app, root)
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    page = client.get('/file_browser')
    assert page.status_code == 200
    assert 'Projects' in page.text and 'guide.txt' in page.text
    assert 'diagram.drawio' not in page.text
    assert 'onclick="showUploadModal()"' not in page.text
    assert 'onclick="showNewFolderModal();' not in page.text
    assert 'onclick="showUploadModal()"' in client.get('/file_browser?path=Projects').text
    assert client.get('/preview/diagram.drawio').status_code == 404
    assert client.post('/save_file', json={'filepath': 'guide.txt', 'content': 'not allowed'}).status_code == 403
    assert client.post('/create_folder', json={'foldername': 'Unapproved'}).status_code == 403
    assert client.post('/create_folder', json={'path': 'Projects', 'foldername': 'PCBs'}).status_code == 200
    assert (root / 'Projects' / 'PCBs').is_dir()
    assert (root / 'guide.txt').read_text(encoding='utf-8') == 'library guide'
    assert not (root / 'Unapproved').exists()


def test_selective_root_keeps_drawio_and_upload_writes_in_open_directories(library_site):
    from io import BytesIO

    app, root = library_site
    enable_selective_library(app, root)
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    for destination, status in [('Projects', 200), ('', 403)]:
        response = client.post('/upload_files', data={
            'files': (BytesIO(b'demo document'), 'notes.txt'), 'path': destination,
        })
        assert response.status_code == status
    assert not (root / 'notes.txt').exists()
    assert client.get('/download/Projects/notes.txt').data == b'demo document'
    assert client.post('/save_file', json={'filepath': 'Projects/board.drawio',
                                         'content': '<mxfile>approved diagram</mxfile>'}).status_code == 200
    page = client.get('/drawio_edit?filepath=Projects/board.drawio')
    assert page.status_code == 200
    assert 'approved diagram' in page.text


def test_todo_direct_access_does_not_grant_file_library_access(library_site):
    app, _ = library_site
    client = app.test_client()
    with client.session_transaction() as current:
        current['todo_direct_access'] = True
    assert client.get('/api/todo/v2/file_tree').status_code == 401



def test_only_explicitly_reconciled_legacy_shares_open_their_original_target(library_site):
    app, root = library_site
    (root / 'retired.txt').write_text('legacy original', encoding='utf-8')
    owner = app.test_client()
    owner.post('/login', data={'password': 'ui1234'})
    # Create pre-cutover records with no library identity.
    kept = owner.post('/create_share', json={'file_path': 'guide.txt', 'password': 'view-only',
                                             'max_visits': 1}).json['data']['share_code']
    withheld = owner.post('/create_share', json={'file_path': 'retired.txt'}).json['data']['share_code']
    missing = owner.post('/create_share', json={'file_path': 'diagram.drawio'}).json['data']['share_code']
    expired = owner.post('/create_share', json={'file_path': 'guide.txt', 'expire_hours': -1}).json['data']['share_code']
    enable_selective_library(app, root)
    (root / 'guide.txt').rename(root / 'Projects' / 'guide.txt')
    (root / 'guide.txt').write_text('different same-name file', encoding='utf-8')
    app.config['FILE_LIBRARY_POLICY']['entries']['retired.txt'] = 'file'
    app.config['FILE_LIBRARY_POLICY']['legacy_shares'] = {
        kept: {'old_path': 'guide.txt', 'path': 'Projects/guide.txt', 'kind': 'file'},
        missing: {'old_path': 'diagram.drawio', 'path': 'Projects/not-present.drawio', 'kind': 'file'},
        expired: {'old_path': 'guide.txt', 'path': 'Projects/guide.txt', 'kind': 'file'},
    }
    guest = app.test_client()
    assert guest.get(f'/share/{withheld}/download').status_code == 404
    assert guest.get(f'/share/{missing}').status_code == 404
    assert guest.get(f'/share/{expired}/download').status_code == 403
    assert guest.get(f'/share/{kept}/download').status_code == 403
    assert guest.post(f'/share/{kept}/verify', json={'password': 'incorrect'}).status_code == 403
    assert guest.post(f'/share/{kept}/verify', json={'password': 'view-only'}).status_code == 200
    page = guest.get(f'/share/{kept}')
    assert page.status_code == 200
    assert guest.get(f'/share/{kept}/download').data == b'library guide'
    assert guest.get(f'/share/{kept}/download').status_code == 403
    assert guest.get(f'/share/{kept}').status_code == 403
    assert app.test_client().post(f'/share/{kept}/verify', json={'password': 'view-only'}).status_code == 403
    assert guest.get('/download/guide.txt').status_code == 302
    assert guest.post('/create_folder', json={'path': 'Projects', 'foldername': 'guest'}).status_code == 401


def test_new_shares_use_only_the_current_library_and_drawio_uses_its_share_endpoint(library_site):
    app, root = library_site
    enable_selective_library(app, root)
    (root / 'diagram.drawio').rename(root / 'Projects' / 'diagram.drawio')
    owner = app.test_client()
    owner.post('/login', data={'password': 'ui1234'})
    code = owner.post('/create_share', json={'file_path': 'Projects/diagram.drawio'}).json['data']['share_code']
    guest = app.test_client()
    page = guest.get(f'/share/{code}/preview')
    assert page.status_code == 200
    assert f'/share/{code}/preview?embed=1' in page.text
    assert 'mxfile' in guest.get(f'/share/{code}/preview?embed=1').text
    assert guest.get('/drawio_embed?filepath=Projects/diagram.drawio').status_code == 302
    app.config['FILE_LIBRARY_POLICY']['id'] = 'another-library'
    assert guest.get(f'/share/{code}/preview').status_code == 404


def test_directory_share_does_not_grant_general_file_access(library_site):
    app, root = library_site
    enable_selective_library(app, root)
    (root / 'Projects' / 'within.txt').write_text('a child', encoding='utf-8')
    owner = app.test_client()
    owner.post('/login', data={'password': 'ui1234'})
    code = owner.post('/create_share', json={'file_path': 'Projects', 'is_directory': True}).json['data']['share_code']
    guest = app.test_client()
    assert guest.get(f'/share/{code}').status_code == 200
    assert guest.get(f'/share/{code}/download').status_code == 404
    assert guest.get('/download/Projects/within.txt').status_code == 302
    assert guest.get('/file_browser?path=Projects').status_code == 302




def test_selective_library_is_shared_by_cad_drawio_and_pdfcraft(library_site):
    import json
    import re

    app, root = library_site
    enable_selective_library(app, root)
    app.config['FILE_LIBRARY_POLICY']['entries'].update({'source.sc': 'file', 'Shared': 'directory'})
    app.config.update(CRAFT_SHARE_DIR='Shared/Craft', CRAFT_PUBLIC_URL='https://craft.test')
    (root / 'source.sc').write_bytes(b'original CAD bytes')
    (root / 'Shared' / 'Craft').mkdir(parents=True)
    guest = app.test_client()
    assert guest.get('/api/cad/library').status_code == 401
    assert guest.get('/craft-share/save').status_code == 403
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    choices = client.get('/api/cad/library').json
    assert choices['writable'] is False and choices['directories'] == ['Projects', 'Shared']
    source = client.get('/api/cad/file?path=source.sc')
    assert source.headers['X-CAD-Writable'] == '0'
    assert source.data == b'original CAD bytes'
    headers = {'X-CAD-Library': choices['library'], 'X-CAD-Version': source.headers['X-CAD-Version']}
    assert client.put('/api/cad/file?path=source.sc', data=b'not allowed', headers=headers).status_code == 403
    headers['X-CAD-Version'] = 'new'
    assert client.put('/api/cad/file?path=Projects/copy.sc', data=source.data, headers=headers).status_code == 201
    assert client.get('/api/cad/file?path=Projects/copy.sc').data == source.data
    target = 'Projects/board.drawio'
    page = client.get('/drawio_main', query_string={'filepath': target})
    library = json.loads(re.search(r'const libraryId = (.*?);', page.text)[1])
    graph = '<mxfile><diagram id="d" name="Page"><mxGraphModel><root><mxCell id="0"/>' \
        '<mxCell id="1" parent="0"/></root></mxGraphModel></diagram></mxfile>'
    save = {'filepath': target, 'content': graph, 'version': 'new', 'library': library}
    assert client.post('/drawio_save', json=save).status_code == 200
    assert client.get('/drawio_main', query_string={'filepath': target}).status_code == 200
    assert client.get(f'/download/{target}').text == graph
    assert client.post('/drawio_save', json={**save, 'filepath': 'blocked.drawio'}).status_code == 403
    assert client.post('/api/craft-share?path=report.pdf', data=b'%PDF-1.7\nexample',
                       headers={'Origin': 'http://localhost', 'Content-Type': 'application/pdf'}).status_code == 201
    assert (root / 'Shared' / 'Craft' / 'report.pdf').read_bytes() == b'%PDF-1.7\nexample'


def test_selective_library_does_not_follow_directory_links(library_site, tmp_path):
    app, root = library_site
    enable_selective_library(app, root)
    private = tmp_path / 'private'
    private.mkdir()
    (private / 'hidden.txt').write_text('private test fixture', encoding='utf-8')
    try:
        (root / 'Projects' / 'external').symlink_to(private, target_is_directory=True)
        (root / 'Projects' / 'redirected').symlink_to(root / 'guide.txt')
    except OSError as error:
        pytest.skip(f'Creating synthetic links is unavailable: {error}')
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    listing = client.get('/file_browser?path=Projects')
    assert 'data-name="external"' not in listing.text
    assert 'data-name="redirected"' not in listing.text
    assert client.get('/download/Projects/external/hidden.txt').status_code == 404
    assert client.get('/api/todo/v2/file_tree/Projects/external').status_code == 404
    assert client.post('/save_file', json={'filepath': 'Projects/redirected', 'content': 'not allowed'}).status_code == 404
    assert (root / 'guide.txt').read_text(encoding='utf-8') == 'library guide'


def test_knowledge_preview_and_directory_choices_follow_the_file_library(library_site):
    app, root = library_site
    enable_selective_library(app, root)
    (root / 'private').mkdir()
    (root / 'private' / 'internal.txt').write_text('internal test document', encoding='utf-8')
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    folders = client.get('/api/knowledge/root-folders').json['items']
    assert [folder['path'] for folder in folders] == ['Projects']
    assert client.get('/api/knowledge/preview?path=private/internal.txt').status_code == 404
    assert client.get('/api/knowledge/preview?path=guide.txt').json['item']['text'] == 'library guide'
    assert client.get('/api/knowledge/preview', query_string={'path': '/guide.txt'}).json['item']['text'] == 'library guide'


def test_read_only_drawio_source_can_be_saved_as_a_copy(library_site):
    import json
    import re

    app, root = library_site
    enable_selective_library(app, root)
    app.config['FILE_LIBRARY_POLICY']['entries']['diagram.drawio'] = 'file'
    graph = '<mxfile><diagram id="d" name="Page"><mxGraphModel><root><mxCell id="0"/>' \
        '<mxCell id="1" parent="0"/></root></mxGraphModel></diagram></mxfile>'
    (root / 'diagram.drawio').write_text(graph, encoding='utf-8')
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    page = client.get('/drawio_main?filepath=diagram.drawio')
    assert page.status_code == 200
    assert '另存到文件库' in page.text and '<option value="Projects">' in page.text
    assert 'let currentFilepath = ""' in page.text
    library = json.loads(re.search(r'const libraryId = (.*?);', page.text)[1])
    payload = {'content': graph, 'version': 'new', 'library': library}
    assert client.post('/drawio_save', json={**payload, 'filepath': 'diagram.drawio'}).status_code == 403
    assert client.post('/drawio_save', json={**payload, 'filepath': 'Projects/copy.drawio'}).status_code == 200
    assert client.get('/download/Projects/copy.drawio').text == graph


def test_share_download_allowance_cannot_be_consumed_twice_by_same_visit(library_site):
    app, _ = library_site
    owner = app.test_client()
    owner.post('/login', data={'password': 'ui1234'})
    code = owner.post('/create_share', json={'file_path': 'guide.txt', 'max_visits': 1}).json['data']['share_code']
    visitor = app.test_client()
    assert visitor.get(f'/share/{code}').status_code == 200
    # Two requests started by the same browser carry the same pre-download cookie.
    concurrent = app.test_client()
    concurrent.set_cookie('session', visitor.get_cookie('session').value)
    assert visitor.get(f'/share/{code}/download').data == b'library guide'
    assert concurrent.get(f'/share/{code}/download').status_code == 403


def test_exclusion_library_show_new_root_folders_without_opening_excluded_paths(library_site):
    app, root = library_site
    (root / 'Projects').mkdir()
    (root / 'Private').mkdir()
    (root / 'Private' / 'hidden.txt').write_text('must not be served', encoding='utf-8')
    app.config['FILE_LIBRARY_POLICY'] = {
        'id': 'restored-test-library', 'exclude': {'Private': 'directory', 'guide.txt': 'file'},
        'writable_directories': ['Projects'],
    }
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    assert 'data-name="2002"' not in client.get('/file_browser').text
    (root / '2002').mkdir()
    (root / '2002' / 'report.txt').write_text('new file', encoding='utf-8')
    page = client.get('/file_browser')
    assert 'data-name="2002"' in page.text
    assert 'data-name="Private"' not in page.text and 'data-name="guide.txt"' not in page.text
    assert client.get('/download/2002/report.txt').data == b'new file'
    assert client.get('/download/Private/hidden.txt').status_code == 404
    assert client.get('/download/private/hidden.txt').status_code == 404
    assert client.get('/preview/guide.txt').status_code == 404
    assert client.post('/create_share', json={'file_path': 'Private/hidden.txt'}).status_code == 404
    assert client.get('/api/knowledge/preview?path=Private/hidden.txt').status_code == 404
    assert client.post('/create_folder', json={'foldername': 'NotFromWeb'}).status_code == 403
    assert client.post('/create_folder', json={'path': 'Projects', 'foldername': 'ExistingWrites'}).status_code == 200
    assert client.post('/create_folder', json={'path': '2002', 'foldername': 'ReadOnly'}).status_code == 403


def test_writable_exclusion_library_restores_creation_without_opening_excluded_paths(library_site):
    app, root = library_site
    (root / 'Private').mkdir()
    app.config['FILE_LIBRARY_POLICY'] = {
        'id': 'restored-test-library', 'exclude': {'Private': 'directory', 'guide.txt': 'file'},
        'root_writable': True,
    }
    client = app.test_client()
    assert client.post('/create_folder', json={'foldername': 'New Project'}).status_code == 401
    assert client.post('/login', data={'password': 'ui1234'}).status_code in {200, 302}
    assert '<i class="fas fa-plus"></i> 新建' in client.get('/file_browser').text
    assert client.post('/create_folder', json={'foldername': 'New Project'}).json['success']
    assert client.post('/create_file', json={'filename': 'root.txt', 'content': 'root file'}).json['success']
    page = client.get('/file_browser?path=New%20Project')
    assert '<i class="fas fa-plus"></i> 新建' in page.text
    payload = {'path': 'New Project', 'filename': 'notes.txt', 'content': 'project file'}
    assert client.post('/create_file', json=payload).json['success']
    assert client.get('/download/root.txt').data == b'root file'
    assert client.get('/download/New%20Project/notes.txt').data == b'project file'
    assert client.post('/create_folder', json={'path': 'private', 'foldername': 'blocked'}).status_code == 404
    assert client.post('/create_file', json={'filename': 'guide.txt'}).status_code == 404
    assert client.get('/download/guide.txt').status_code == 404


def test_writable_library_cannot_upload_over_an_excluded_root_file(library_site):
    from io import BytesIO

    app, root = library_site
    app.config['FILE_LIBRARY_POLICY'] = {
        'id': 'restored-test-library', 'exclude': {'guide.txt': 'file'}, 'root_writable': True,
    }
    client = app.test_client()
    client.post('/login', data={'password': 'ui1234'})
    response = client.post('/upload_files', data={
        'files': [(BytesIO(b'blocked'), 'GUIDE.TXT'), (BytesIO(b'allowed'), 'notes.txt')],
    })
    assert response.status_code == 207
    assert (root / 'guide.txt').read_text(encoding='utf-8') == 'library guide'
    assert client.get('/download/notes.txt').data == b'allowed'
