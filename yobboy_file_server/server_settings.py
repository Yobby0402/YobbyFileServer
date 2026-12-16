"""Production-only administration and module availability."""
import hmac
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from flask import abort, redirect, render_template, request, url_for

from .craft_admin import register_craft_admin
from .logging_setup import get_logs_dir
from .server_admin import AdminGrants, admin_token, grant_admin


def register_server_settings(app, is_logged_in):
    from .main import apply_upload_size_config

    app.extensions['server_admin_grants'] = AdminGrants()
    register_craft_admin(app, is_logged_in)
    state_path = Path(app.config['DATA_DIR']) / 'server-settings.json'
    lock = Lock()
    if state_path.is_file():
        saved = json.loads(state_path.read_text(encoding='utf-8'))
        app.config.update({key: saved[key] for key in ('MAX_UPLOAD_SIZE_MB', 'GAMES_ENABLED', 'CAD_ENABLED', 'PCB_ENABLED') if key in saved})
        apply_upload_size_config(app, app.config['MAX_UPLOAD_SIZE_MB'])

    @app.get('/healthz')
    def healthz():
        return {'status': 'ready'}

    @app.before_request
    def enforce_modules():
        path = request.path
        if not app.config.get('GAMES_ENABLED', True) and (
            path == '/games' or path.startswith(('/games/', '/api/games/', '/static/games/'))
        ):
            abort(503)
        if path.startswith('/static/solidcraft/') and not is_logged_in():
            abort(403)
        if not app.config.get('CAD_ENABLED', True) and path.startswith(
            ('/cad/', '/api/cad/', '/static/solidcraft/')
        ):
            abort(503)
        if not app.config.get('PCB_ENABLED', True) and path.startswith(
            ('/pcb-assembly', '/api/pcb-assembly/', '/static/css/pcb_assembly.css', '/static/js/pcb_assembly.js')
        ):
            abort(503)

    @app.after_request
    def prevent_settings_cache(response):
        if request.endpoint == 'server_settings':
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.route('/server-settings', methods=['GET', 'POST'])
    def server_settings():
        if not is_logged_in():
            return redirect(url_for('login'))
        if request.method == 'POST' and request.form.get('action') == 'unlock':
            password = str(app.config.get('ADMIN_PASSWORD') or '')
            supplied = request.form.get('admin_password', '')
            if request.headers.get('Sec-Fetch-Site') == 'cross-site' or not password or not hmac.compare_digest(
                supplied.encode(), password.encode()
            ):
                abort(403)
            grant_admin()
            return redirect(url_for('server_settings'))
        csrf = admin_token()
        if request.method == 'POST':
            if request.form.get('action') != 'save':
                abort(400)
            if not csrf or not hmac.compare_digest(csrf.encode(), request.form.get('csrf', '').encode()):
                abort(403)
            try:
                upload = int(request.form['upload'])
                if upload < 0:
                    raise ValueError
            except (ValueError, KeyError):
                abort(400)
            settings = {'MAX_UPLOAD_SIZE_MB': upload,
                        'GAMES_ENABLED': request.form.get('games') == 'on',
                        'CAD_ENABLED': request.form.get('cad') == 'on',
                        'PCB_ENABLED': request.form.get('pcb') == 'on'}
            with lock:
                state_path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(mode='w', encoding='utf-8', dir=state_path.parent, delete=False) as stream:
                    pending = Path(stream.name)
                    json.dump(settings, stream)
                try:
                    pending.replace(state_path)
                finally:
                    pending.unlink(missing_ok=True)
                app.config.update(settings)
                apply_upload_size_config(app, upload)
                if not settings['PCB_ENABLED']:
                    manager = app.config.get('PCB_ASSEMBLY_MANAGER')
                    running = manager.receiver_status() if manager else None
                    if running and running['listening']:
                        manager.stop_receiver(running['session_id'])
            return redirect(url_for('server_settings', saved=1))
        logs = ''
        if csrf:
            try:
                with (Path(app.config.get('LOG_DIR') or get_logs_dir()) / 'app.log').open('rb') as stream:
                    stream.seek(max(0, stream.seek(0, 2) - 12000))
                    logs = stream.read().decode('utf-8', errors='replace')
            except OSError:
                pass
        return render_template('server_settings.html', csrf=csrf, logs=logs), 200 if csrf else 403


class GameSocketGate:
    """Apply the same persistent switch to existing and new game connections."""

    def __init__(self, socketio, app):
        self.socketio = socketio
        self.app = app

    def emit(self, *args, **kwargs):
        if self.app.config.get('GAMES_ENABLED', True):
            return self.socketio.emit(*args, **kwargs)

    def start_background_task(self, *args, **kwargs):
        return self.socketio.start_background_task(*args, **kwargs)

    def on(self, message, namespace=None):
        from functools import wraps

        def register(handler):
            @wraps(handler)
            def wrapped(*args, **kwargs):
                if message != 'disconnect' and (
                    'logged_in' not in session or not self.app.config.get('GAMES_ENABLED', True)
                ):
                    return False if message == 'connect' else {'error': '游戏未启用'}
                return handler(*args, **kwargs)

            return self.socketio.on(message, namespace=namespace)(wrapped)

        return register
