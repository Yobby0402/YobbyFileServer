from flask import Flask
from yobboy_file_server.craft_share import register_craft_share


def test_pdfcraft_save_is_restricted_and_never_overwrites(tmp_path):
    app = Flask(__name__)
    app.config.update(ROOT_DIR=str(tmp_path), CRAFT_SHARE_DIR='Craft', CRAFT_PUBLIC_URL='https://craft.test')
    register_craft_share(app, lambda: False)
    assert app.test_client().get('/api/craft-share').status_code == 403
    app = Flask(__name__)
    app.config.update(ROOT_DIR=str(tmp_path), CRAFT_SHARE_DIR='Craft', CRAFT_PUBLIC_URL='https://craft.test')
    (tmp_path / 'Craft' / 'Projects').mkdir(parents=True)
    register_craft_share(app, lambda: True)
    client = app.test_client()
    assert client.get('/api/craft-share').json['directories'] == ['Projects']
    origin = {'Origin': 'http://localhost', 'Content-Type': 'application/pdf'}
    def save(path, headers=origin, body=b'%PDF-1.7\nexample'):
        return client.post('/api/craft-share?path=' + path, headers=headers, data=body)
    assert save('Projects/report.pdf', {**origin, 'Origin': 'https://elsewhere.test'}).status_code == 403
    assert save('../report.pdf').status_code == 400
    assert save('Projects/notpdf.pdf', body=b'not a PDF').status_code == 400
    assert save('Projects/report.txt').status_code == 400
    assert save('Projects/report.pdf').status_code == 201
    assert save('Projects/report.pdf', body=b'%PDF-1.7\nchanged').status_code == 409
    assert (tmp_path / 'Craft/Projects/report.pdf').read_bytes() == b'%PDF-1.7\nexample'
