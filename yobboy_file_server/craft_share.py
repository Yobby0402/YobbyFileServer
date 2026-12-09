"""Write-only PdfCraft destination under an explicitly configured library directory."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from flask import abort, jsonify, render_template, request

from .cad_files import CadFileError, resolve

MAX_PDF_BYTES = 64 * 1024 * 1024


def register_craft_share(app, is_logged_in):
    def craft_origin():
        url = urlsplit(app.config.get('CRAFT_PUBLIC_URL', ''))
        return f'{url.scheme}://{url.netloc}' if url.scheme == 'https' and url.netloc else None

    @app.get('/craft-share/save')
    def craft_share_save():
        if not is_logged_in():
            return '请先在 YFS 登录，然后重新选择保存到 YFS。', 403
        if not craft_origin():
            abort(404)
        response = app.make_response(render_template('craft_share_save.html', craft_origin=craft_origin()))
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/api/craft-share', methods=['GET', 'POST'])
    def craft_share():
        if request.method == 'POST' and request.headers.get('Origin') != request.host_url.rstrip('/'):
            abort(403)
        if not is_logged_in():
            abort(403)
        configured = app.config.get('CRAFT_SHARE_DIR', '')
        if not configured:
            return jsonify(error='YFS 共享盘未配置'), 503
        relative = request.args.get('path', '')
        try:
            library = Path(app.config['ROOT_DIR']).resolve()
            root = resolve(library, configured, directory=True)
            if root.resolve() != root:
                raise CadFileError('共享盘不能使用符号链接')
            if request.method == 'GET':
                folder = resolve(root, relative, directory=True)
                if folder.resolve() != folder:
                    raise CadFileError('不支持符号链接目录')
                return jsonify(directories=sorted(child.name for child in folder.iterdir()
                                                  if child.is_dir() and not child.is_symlink()))
            target = resolve(root, relative, extensions={'.pdf'})
            if target.parent.resolve() != target.parent:
                raise CadFileError('不支持符号链接目录')
            if target.exists() or target.is_symlink():
                return jsonify(error='同名文件已存在，请另存为'), 409
            if request.mimetype != 'application/pdf':
                return jsonify(error='只支持 PDF'), 415
            limit = min(MAX_PDF_BYTES, app.config.get('MAX_CONTENT_LENGTH') or MAX_PDF_BYTES)
            request.max_content_length = limit
            if request.content_length is not None and request.content_length > limit:
                abort(413)
            with NamedTemporaryFile(dir=target.parent, prefix='.craft-', delete=False) as output:
                pending = Path(output.name)
            try:
                with pending.open('wb') as output:
                    prefix = request.stream.read(5)
                    if prefix != b'%PDF-':
                        return jsonify(error='文件不是 PDF'), 400
                    output.write(prefix)
                    while chunk := request.stream.read(1024 * 1024):
                        output.write(chunk)
                    output.flush()
                    os.fsync(output.fileno())
                target = resolve(root, relative, extensions={'.pdf'})
                try:
                    if os.name == 'nt':
                        pending.rename(target)
                    else:
                        os.link(pending, target)
                except FileExistsError:
                    return jsonify(error='同名文件已存在，请另存为'), 409
            finally:
                pending.unlink(missing_ok=True)
            return jsonify(path=f'{configured}/{relative}'), 201
        except CadFileError as error:
            return jsonify(error=str(error)), error.status
        except OSError:
            return jsonify(error='无法访问共享盘，请检查服务器存储及权限'), 503
