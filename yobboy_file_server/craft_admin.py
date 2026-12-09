"""Application lifecycle management behind the existing YFS administrator grant."""
import hmac
import re

from flask import Blueprint, abort, redirect, render_template, request, url_for

from .application_status import CRAFT_CATALOG
from .craft_admin_client import CraftUnavailable, craft_admin_action, craft_admin_status
from .server_admin import admin_token


ACTIONS = {
    'enable': '启用', 'disable': '停用', 'check': '检查更新', 'update': '立即更新',
    'apply': '应用待切换版本', 'pin': '固定版本', 'unpin': '取消固定',
    'rollback': '回退', 'allow': '重新允许版本',
}
VERSION_ACTIONS = ('pin', 'rollback', 'allow')
VERSION_LIMIT = 80
KNOWN_APPS = {app['id'] for app in CRAFT_CATALOG}


def register_craft_admin(app, is_logged_in):
    panel = Blueprint('craft_admin', __name__, url_prefix='/server-settings/craft')

    @panel.before_request
    def authorize():
        csrf = admin_token() if is_logged_in() else None
        if not csrf:
            abort(403)
        if request.method == 'POST':
            origin = app.config.get('YFS_PUBLIC_URL') or request.host_url.rstrip('/')
            if (request.headers.get('Sec-Fetch-Site', 'none') not in ('same-origin', 'none')
                    or request.headers.get('Origin', origin) != origin
                    or not hmac.compare_digest(csrf.encode(), request.form.get('csrf', '').encode())):
                abort(403)

    @panel.after_request
    def private(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "frame-ancestors 'none'"
        return response

    def render(data=None, notice=None, status=200):
        apps = [item for item in data['status']['apps'] if item.get('id') in KNOWN_APPS] if data else []
        return render_template('craft_admin.html', data=data, apps=apps, actions=ACTIONS,
                               csrf=admin_token(), notice=notice,
                               version_actions=VERSION_ACTIONS, version_limit=VERSION_LIMIT), status

    @panel.get('')
    def index():
        try:
            data = craft_admin_status(app.config)
        except CraftUnavailable:
            return render(status=503)
        return render(data, '操作已提交' if request.args.get('submitted') == '1' else None)

    @panel.post('/<app_id>')
    def action(app_id):
        action = request.form.get('action')
        version = request.form.get('version', '').strip()
        if app_id not in KNOWN_APPS or action not in ACTIONS:
            abort(400)
        if action in ('pin', 'allow') and not version:
            abort(400)
        if version and (action not in VERSION_ACTIONS or len(version) > VERSION_LIMIT
                        or not re.fullmatch(r'[\w.+-]+', version, re.ASCII)):
            abort(400)
        try:
            status = craft_admin_action(app.config, app_id, action, version)
        except CraftUnavailable:
            return render(status=503)
        if status != 202:
            return render(notice='Craft 未接受此操作，请返回管理列表确认工具状态。', status=status)
        return redirect(url_for('craft_admin.index', submitted=1), 303)

    app.register_blueprint(panel)
