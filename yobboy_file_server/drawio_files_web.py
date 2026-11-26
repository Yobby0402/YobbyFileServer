"""The browser and external client see the same version of each Draw.io file."""
from flask import jsonify, redirect, render_template, request, url_for

from . import cad_files
from .drawio_documents import inspect_graph


def register_drawio_files(app, logged_in, extensions):
    @app.get('/drawio_main')
    def drawio_main():
        if not logged_in():
            return redirect(url_for('login'))
        root, identity = cad_files.library(app.config)
        name = request.args.get('filepath', '').lstrip('/')
        data, version = b'', 'new'
        if name:
            path = cad_files.resolve(root, name, extensions=extensions, allow_missing_parent=True)
            if path.exists():
                data, version = cad_files.read(path, max_bytes=None)
        return render_template('drawio_main.html', filepath=name, diagram_content=data.decode('utf-8-sig'),
                               diagram_version=version, library_id=identity)

    @app.post('/drawio_save')
    def drawio_save():
        if not logged_in():
            return jsonify(error='请先登录'), 401
        if (request.headers.get('Origin') not in (None, request.host_url.rstrip('/'))
                or request.headers.get('Sec-Fetch-Site') == 'cross-site'):
            return jsonify(error='不允许跨站保存'), 403
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get('content'), str):
            return jsonify(error='缺少图表内容'), 400
        root, identity = cad_files.library(app.config)
        if data.get('library') != identity:
            return jsonify(error='文件库已切换或页面已过期，请重新打开图纸'), 409
        creating = data.get('version') == 'new'
        path = cad_files.resolve(root, data.get('filepath'), extensions=extensions, allow_missing_parent=creating)
        content = data['content'].encode('utf-8')
        try:
            inspect_graph(content, limit=None, summarize=False)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if creating:
            path.parent.mkdir(parents=True, exist_ok=True)
        version, _ = cad_files.save_versioned(path, content, data.get('version'), max_bytes=None)
        return jsonify(success=True, version=version)
