"""Native public-client OAuth: loopback callback + S256 PKCE; only the desktop can approve."""
import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit

from flask import jsonify, redirect, render_template, request

from .access import digest


def resource_url():
    return request.host_url.rstrip('/') + '/mcp'


def loopback(uri):
    try:
        u = urlsplit(uri)
        return (u.scheme == 'http' and u.hostname in {'localhost', '127.0.0.1', '::1'} and u.port
                and not u.username and not u.password and not u.fragment and not u.query and '\\' not in uri)
    except (ValueError, TypeError):
        return False


def oauth_routes(api, store, library):
    def failure(error='invalid_request'):
        return jsonify(error=error), 400

    @api.post('/mcp/oauth/register')
    def register():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return failure()
        uris = data.get('redirect_uris')
        if not isinstance(uris, list) or not 1 <= len(uris) <= 4 or not all(isinstance(u, str) and loopback(u) for u in uris):
            return failure('invalid_redirect_uri')
        name = data.get('client_name') or '未命名客户端'
        if not isinstance(name, str) or len(name) > 120 or any(not c.isprintable() for c in name):
            return failure('invalid_client_metadata')
        cid = secrets.token_urlsafe(24)
        with store.enabled_transaction(library()) as (db, _):
            now = time.time()
            db.execute('DELETE FROM requests WHERE deadline<?', (now - 3600,))
            db.execute('DELETE FROM clients WHERE created<? AND id NOT IN (SELECT client FROM grants) AND id NOT IN (SELECT client FROM requests)', (now - 86400,))
            if db.execute('SELECT COUNT(*) FROM clients').fetchone()[0] >= 512:
                return jsonify(error='temporarily_unavailable'), 429
            db.execute('INSERT INTO clients VALUES(?,?,?,?)', (cid, name, json.dumps(uris), now))
        return jsonify(client_id=cid, client_name=name, redirect_uris=uris, token_endpoint_auth_method='none',
                       grant_types=['authorization_code', 'refresh_token'], response_types=['code']), 201

    @api.get('/mcp/oauth/authorize')
    def authorize():
        a = request.args
        cid, uri, proof = a.get('client_id'), a.get('redirect_uri'), a.get('code_challenge', '')
        resource = resource_url()
        if (a.get('response_type') != 'code' or a.get('code_challenge_method') != 'S256' or
                not re.fullmatch(r'[A-Za-z0-9_-]{43}', proof) or a.get('resource', resource) != resource or
                a.get('scope', 'designs') not in ('', 'designs') or len(a.get('state', '')) > 1024):
            return failure()
        state = a.get('state', '')
        key = digest(json.dumps([cid, uri, state, proof, resource]))
        with store.enabled_transaction(library()) as (db, _):
            client = db.execute('SELECT redirects FROM clients WHERE id=?', (cid,)).fetchone()
            if not client or uri not in json.loads(client['redirects']):
                return failure('invalid_client')
            now = time.time()
            r = db.execute('SELECT * FROM requests WHERE id=?', (key,)).fetchone()
            if r is None:
                if db.execute("SELECT COUNT(*) FROM requests WHERE deadline>? AND status='pending'", (now,)).fetchone()[0] >= 8:
                    return jsonify(error='temporarily_unavailable'), 429
                db.execute("INSERT INTO requests VALUES(?,?,?,?,?,?,?,'pending',NULL,NULL)",
                           (key, cid, request.remote_addr, uri, proof, resource, now + 60))
            elif r['status'] == 'allowed' and r['code_expires'] > now:
                code = secrets.token_urlsafe(40)
                db.execute("UPDATE requests SET status='issued',code=?,code_expires=? WHERE id=?", (digest(code), now + 60, key))
                return redirect(uri + '?' + urlencode({'code': code, 'state': state}))
            elif r['status'] != 'pending' or r['deadline'] <= now:
                return redirect(uri + '?' + urlencode({'error': 'access_denied', 'state': state}))
        return render_template('external_mcp_approval.html')

    @api.post('/mcp/oauth/token')
    def token():
        f = request.form
        cid = f.get('client_id', '')
        resource = resource_url()
        if f.get('resource', resource) != resource:
            return failure('invalid_target')
        with store.enabled_transaction(library()) as (db, _):
            if f.get('grant_type') == 'authorization_code':
                v = f.get('code_verifier', '')
                if not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', v):
                    return failure('invalid_grant')
                challenge = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip('=')
                changed = db.execute("""UPDATE requests SET status='used',code=NULL WHERE client=? AND code=?
                    AND status='issued' AND code_expires>? AND challenge=? AND redirect=? AND resource=?""",
                    (cid, digest(f.get('code', '')), time.time(), challenge, f.get('redirect_uri'), resource)).rowcount
            elif f.get('grant_type') == 'refresh_token':
                changed = db.execute('DELETE FROM grants WHERE client=? AND refresh=? AND resource=?',
                                     (cid, digest(f.get('refresh_token', '')), resource)).rowcount
            else:
                return failure('unsupported_grant_type')
            if not changed:
                return failure('invalid_grant')
            access, refresh = secrets.token_urlsafe(40), secrets.token_urlsafe(48)
            db.execute('INSERT OR REPLACE INTO grants VALUES(?,?,?,?,?)',
                       (cid, resource, digest(access), digest(refresh), time.time() + 3600))
        return jsonify(access_token=access, refresh_token=refresh, expires_in=3600, token_type='Bearer', scope='designs')
