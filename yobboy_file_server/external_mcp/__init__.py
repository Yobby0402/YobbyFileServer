"""Same-port, stateless Streamable HTTP design endpoint; separate from the internal stdio tools."""
import ipaddress
from pathlib import Path
import socket
from urllib.parse import urlsplit

from flask import Blueprint, abort, jsonify, request

from .access import Access, Denied, installed_access
from .oauth import oauth_routes, resource_url
from .protocol import dispatch


def register_external_mcp(app):
    api = Blueprint('external_design', __name__)
    production = app.config.get('YFS_PRODUCTION', False)
    if production:
        store = Access(Path(app.config['DATA_DIR']) / 'design-mcp' / 'access.db')
    elif app.testing and app.config.get('EXTERNAL_MCP_DB'):
        store = Access(app.config['EXTERNAL_MCP_DB'])
    else:
        store = installed_access(app.config.get('CONFIG_FILE'))

    def library():
        return app.config.get('ROOT_DIR') or ''

    oauth_routes(api, store, library)

    @api.errorhandler(Denied)
    def unauthorized(_error):
        url = request.host_url.rstrip('/') + '/.well-known/oauth-protected-resource/mcp'
        return jsonify(error='unauthorized'), 401, {'WWW-Authenticate': f'Bearer resource_metadata="{url}"'}

    @api.before_request
    def enabled():
        if production and not request.is_secure:
            abort(403)
        main_port = app.config.get('PORT')
        if main_port and str(request.environ.get('SERVER_PORT')) != str(main_port):
            abort(404)  # The optional serial HTTPS listener shares this WSGI app, not this capability.
        host = urlsplit(request.host_url).hostname
        try:
            addr = ipaddress.ip_address(request.remote_addr or '')
            if not (addr.is_private or addr.is_loopback):
                abort(403)
            if host not in {'localhost', socket.gethostname().lower()} and not ipaddress.ip_address(host).is_private:
                abort(403)
        except (TypeError, ValueError):
            abort(403)
        if request.headers.get('Origin') not in (None, request.host_url.rstrip('/')):
            abort(403)
        request.max_content_length = (10 * 1024 * 1024 if request.path == '/mcp' else 16 * 1024)
        if not store.active(library()):
            abort(404)

    @api.after_request
    def no_store(reply):
        reply.headers.update({'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})
        return reply

    @api.get('/.well-known/oauth-protected-resource')
    @api.get('/.well-known/oauth-protected-resource/mcp')
    def resource():
        base = request.host_url.rstrip('/')
        return jsonify(resource=resource_url(), authorization_servers=[base], scopes_supported=['designs'])

    @api.get('/.well-known/oauth-authorization-server')
    def metadata():
        base = request.host_url.rstrip('/')
        return jsonify(issuer=base, registration_endpoint=base + '/mcp/oauth/register',
                       authorization_endpoint=base + '/mcp/oauth/authorize', token_endpoint=base + '/mcp/oauth/token',
                       response_types_supported=['code'], grant_types_supported=['authorization_code', 'refresh_token'],
                       code_challenge_methods_supported=['S256'], token_endpoint_auth_methods_supported=['none'],
                       scopes_supported=['designs'])

    @api.route('/mcp', methods=['GET', 'POST', 'DELETE'])
    def endpoint():
        auth = request.headers.get('Authorization', '').split()
        if len(auth) != 2 or auth[0].lower() != 'bearer':
            return unauthorized(None)
        resource = resource_url()
        with store.grant(auth[1], resource, library()) as (_, epoch):
            pass  # Pin this request before reading its body; pause/resume must not revive it.

        def guard():
            return store.grant(auth[1], resource, library(), epoch)
        return dispatch(guard, app.config if production else None)

    app.register_blueprint(api)
