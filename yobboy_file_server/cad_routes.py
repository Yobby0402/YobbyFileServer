"""HTTP boundary for the independent CAD editor and its file library."""
import threading
from pathlib import Path
from urllib.parse import urlsplit

from flask import jsonify, redirect, render_template, request, url_for

from . import cad_files, file_library


def register_cad_routes(app, is_logged_in):
    save_lock = threading.RLock()

    def authorize():
        if not is_logged_in():
            raise cad_files.CadFileError('请先登录站点', 401)
        if request.method == 'PUT':
            origin = request.headers.get('Origin')
            try:
                parsed = urlsplit(origin) if origin else None
            except ValueError:
                raise cad_files.CadFileError('不允许跨站保存', 403) from None
            if ((parsed and (parsed.scheme != request.scheme or parsed.netloc != request.host))
                    or request.headers.get('Sec-Fetch-Site') == 'cross-site'):
                raise cad_files.CadFileError('不允许跨站保存', 403)

    @app.errorhandler(cad_files.CadFileError)
    def cad_error(error):
        response = jsonify(error=str(error))
        response.headers['Cache-Control'] = 'no-store'
        return response, error.status

    @app.get('/cad/')
    def cad_editor():
        if not is_logged_in():
            return redirect(url_for('login', next=request.full_path.rstrip('?')))
        runtime = Path(app.static_folder) / 'solidcraft' / 'index.html'
        response = app.make_response(render_template('cad_editor.html'))
        if not runtime.is_file():
            response.status_code = 503
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/api/cad/library')
    def cad_library():
        authorize()
        _, identity = cad_files.library(app.config)
        relative = request.args.get('path', '')
        directory = cad_files.resolve_library(app.config, relative, directory=True)
        try:
            folders = sorted(cad_files.library_directories(app.config, relative, directory))
        except OSError:
            raise cad_files.CadFileError('无法读取目录，请检查文件库权限', 403) from None
        response = jsonify(library=identity, path=relative, directories=folders,
                           writable=file_library.writable(app.config, relative))
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/api/cad/file', methods=['GET', 'PUT'])
    def cad_file():
        authorize()
        try:
            with save_lock:
                _, identity = cad_files.library(app.config)
                relative = request.args.get('path', '')
                saving = request.method == 'PUT'
                path = cad_files.resolve_library(app.config, relative, write=saving, missing=True)
                if request.method == 'GET':
                    data, version = cad_files.read(path)
                    response = app.response_class(data, mimetype='application/octet-stream')
                    response.headers['X-CAD-Library'] = identity
                    response.headers['X-CAD-Version'] = version
                    response.headers['X-CAD-Writable'] = '1' if file_library.writable(app.config, relative) else '0'
                    response.headers['Cache-Control'] = 'no-store'
                    response.headers['X-Content-Type-Options'] = 'nosniff'
                    return response
                if request.headers.get('X-CAD-Library') != identity:
                    raise cad_files.CadFileError('文件库已切换，请重新选择保存位置', 409)
                if request.content_length and request.content_length > cad_files.MAX_FILE_BYTES:
                    raise cad_files.CadFileError('文件超过 64 MiB 限制', 413)
                data = request.stream.read(cad_files.MAX_FILE_BYTES + 1)
                if cad_files.library(app.config)[1] != identity:
                    raise cad_files.CadFileError('文件库已切换，请重新选择保存位置', 409)
                version, created = cad_files.save(path, data, request.headers.get('X-CAD-Version'))
                response = jsonify(library=identity, version=version)
                response.headers['Cache-Control'] = 'no-store'
                return response, 201 if created else 200
        except OSError:
            app.logger.exception('CAD file operation failed')
            return jsonify(error='文件读写失败，请检查目录权限后重试；当前编辑内容尚未保存'), 500
