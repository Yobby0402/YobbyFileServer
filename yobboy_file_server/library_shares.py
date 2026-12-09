"""Map old shares only through a private, operator-reviewed original-target mapping."""
from pathlib import Path

from flask import request, session

from . import file_library


def library_id(config):
    policy = config.get('FILE_LIBRARY_POLICY')
    if policy is not None:
        return policy['id']
    return None


def target(config, link):
    if not link:
        raise file_library.LibraryError('分享链接不存在或已失效')
    scope = library_id(config)
    kind = 'directory' if link['is_directory'] else 'file'
    relative = link['file_path']
    if link['library_id'] is not None:
        if link['library_id'] != scope:
            raise file_library.LibraryError('分享链接不属于此文件库')
    elif scope is not None:
        mapping = config['FILE_LIBRARY_POLICY'].get('legacy_shares', {}).get(link['share_code'])
        if not isinstance(mapping, dict) or mapping.get('old_path') != relative or mapping.get('kind') != kind:
            raise file_library.LibraryError('分享链接未确认原目标')
        relative = mapping.get('path')
    if not file_library.parts(relative):
        raise file_library.LibraryError('分享链接未确认原目标')
    path = file_library.resolve(config, relative, kind=kind)
    return path, relative


def _key(config, relative):
    return [library_id(config), str(Path(config['ROOT_DIR']).resolve()), relative]


def verified(config, code, relative):
    return session.get(f'share_verified_{code}') == _key(config, relative)


def mark_verified(config, code, relative):
    session[f'share_verified_{code}'] = _key(config, relative)


def admit(manager, config, link, relative, action, *, embedded_preview=False, ranged_preview=False):
    target_key = _key(config, relative)
    code = link['share_code']
    visit_key = f'share_visit_{code}'
    visit = session.get(visit_key, {})
    same_visit = isinstance(visit, dict) and visit.get('target') == target_key
    visit_id = visit.get('id') if same_visit else None
    available = set(visit.get('actions', [])) if visit_id is not None else set()
    continuing = action == 'preview' and ranged_preview and request.range is not None and 'range' in available
    admitted = action in available or continuing
    password = link['password'] if verified(config, code, relative) else None
    result = manager.verify_share_link(code, password, admitted=admitted)
    if not result['valid']:
        return result['reason']
    if request.method == 'HEAD':
        return None
    if admitted and not continuing:
        admitted = manager.claim_visit_action(code, visit_id, action)
    if not admitted:
        visit_id = manager.record_visit(code, request.remote_addr or 'unknown', request.headers.get('User-Agent', ''))
        if visit_id is None:
            return '访问次数已达上限'
        available = set()
    if link['max_visits'] > 0:
        if action == 'landing':
            available = {'preview', 'download'}
        else:
            available.discard(action)
            if action == 'preview' and embedded_preview:
                available.add('embed')
            if action == 'preview' and ranged_preview:
                available.add('range')
        session[visit_key] = {'id': visit_id, 'target': target_key, 'actions': sorted(available)}
    return None
