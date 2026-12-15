"""Resolve file-library paths without fallback roots or filesystem links."""
import json
import os
from pathlib import Path
import re
import stat


class LibraryError(ValueError):
    def __init__(self, message, status=404):
        super().__init__(message)
        self.status = status


def parts(relative):
    if not isinstance(relative, str):
        raise LibraryError('无效的文件路径', 403)
    # Legacy browser forms use backslashes on Windows, and a single leading slash.
    relative = relative.replace('\\', '/')
    items = relative.removeprefix('/').split('/') if relative not in ('', '/') else []
    if any(not part or part in {'.', '..'} or any(ord(c) < 32 or c == ':' for c in part)
           or (os.name == 'nt' and part.endswith(('.', ' '))) for part in items):
        raise LibraryError('无效的文件路径', 403)
    return items


def _entry_map(entries):
    return isinstance(entries, dict) and all(parts(name) == [name] and kind in ('file', 'directory')
                                             for name, kind in entries.items())


def _name_key(name):
    return name.rstrip(' .').casefold()


def _excluded(policy, name):
    return any(_name_key(entry) == _name_key(name) for entry in policy.get('exclude', ()))


def read_policy(filename):
    if not filename:
        return None
    with open(filename, encoding='utf-8-sig') as policy_file:
        policy = json.load(policy_file)
    if (not isinstance(policy, dict) or not isinstance(policy.get('id'), str) or not policy['id'].strip()
            or not isinstance(policy.get('legacy_shares', {}), dict)
            or ('entries' in policy) == ('exclude' in policy)):
        raise ValueError('Invalid YFS file-library policy')
    if 'entries' in policy:
        if not _entry_map(policy['entries']):
            raise ValueError('Invalid YFS file-library entries')
    else:
        if not isinstance(policy.get('root_writable', False), bool):
            raise ValueError('YFS file-library root_writable must be true or false')
        write_dirs = policy.get('writable_directories', [])
        if (not _entry_map(policy['exclude']) or not isinstance(write_dirs, list)
                or not all(isinstance(name, str) and parts(name) == [name] and not _excluded(policy, name)
                           for name in write_dirs)):
            raise ValueError('Invalid YFS file-library exclusions or writable directories')
    return policy


def validate_mounts(config):
    """Fail closed on an unexpected Docker library layout."""
    policy = config.get('FILE_LIBRARY_POLICY')
    if policy is None:
        return
    root = Path(config['ROOT_DIR']).resolve()
    entries = policy.get('entries')
    expected = {root: 'ro'}
    if entries is not None:
        expected.update({root / name: 'rw' if kind == 'directory' else 'ro' for name, kind in entries.items()})
    else:
        if policy.get('root_writable', False):
            expected[root] = 'rw'
        expected.update({root / name: 'rw' for name in policy.get('writable_directories', [])})
        expected.update({root / name: 'ro' for name in policy['exclude']})
    mounts = {}
    with open('/proc/self/mountinfo', encoding='utf-8') as mountinfo:
        for line in mountinfo:
            _, _, _, _, escaped, flags, *_ = line.split()
            mount = Path(re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), escaped))
            if mount.is_relative_to(root):
                if mount in mounts:
                    raise RuntimeError('Overlapping YFS file-library mount')
                mounts[mount] = flags.split(',')[0]
    if mounts != expected:
        raise RuntimeError('YFS file-library mounts do not match the approved layout')
    if entries is not None:
        if {child.name for child in root.iterdir()} != entries.keys():
            raise RuntimeError('YFS file-library mounts do not match the approved entries')
        for name, kind in entries.items():
            resolve(config, name, kind=kind)
    else:
        for name, kind in policy['exclude'].items():
            mask = resolve({'ROOT_DIR': root}, name, kind=kind)
            if (any(mask.iterdir()) if kind == 'directory' else mask.stat().st_size != 0):
                raise RuntimeError('YFS file-library exclusion must be masked by an empty bind')
        for name in policy.get('writable_directories', []):
            resolve(config, name, kind='directory')


def writable(config, relative):
    policy = config.get('FILE_LIBRARY_POLICY')
    items = parts(relative)
    if policy is None:
        return True
    if 'exclude' in policy:
        if items and _excluded(policy, items[0]):
            return False
        return policy.get('root_writable', False) or bool(items and items[0] in policy.get('writable_directories', []))
    return bool(items and policy['entries'].get(items[0]) == 'directory')


def children(config, relative, directory):
    for entry in directory.iterdir():
        try:
            yield resolve(config, '/'.join(filter(None, (relative, entry.name))))
        except LibraryError:
            continue


def resolve(config, relative='', *, kind=None, write=False, missing=False):
    items = parts(relative)
    policy = config.get('FILE_LIBRARY_POLICY')
    entries = policy.get('entries') if policy is not None else None
    if policy is not None and items and _excluded(policy, items[0]):
        raise LibraryError('目标不在文件库开放范围内')
    if policy is not None and write and not writable(config, relative):
        raise LibraryError('此文件库位置为只读', 403)
    top_kind = entries.get(items[0]) if entries is not None and items else None
    if entries is not None and items and (top_kind is None or (len(items) > 1 and top_kind != 'directory')):
        raise LibraryError('目标不在文件库开放范围内')
    root = config.get('ROOT_DIR')
    if not root or not Path(root).is_dir():
        raise LibraryError('文件库不可用')
    path = Path(root).resolve()
    for index, part in enumerate(items):
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            if not missing or (entries is not None and index == 0):
                raise LibraryError('文件或目录不存在') from None
            return path.joinpath(*items[index + 1:])
        except OSError:
            raise LibraryError('文件或目录不可用') from None
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise LibraryError('文件库不提供目录链接或符号链接')
        expected = top_kind if index == 0 else None
        required = kind if index == len(items) - 1 else 'directory'
        actual = 'directory' if stat.S_ISDIR(info.st_mode) else 'file' if stat.S_ISREG(info.st_mode) else None
        if actual is None or (expected and actual != expected) or (required and actual != required):
            raise LibraryError('文件或目录类型不匹配')
    if not items and kind == 'file':
        raise LibraryError('文件不存在')
    return path


def resolve_git(config, repository, relative, *, write=False):
    """Use only the configured Git work directory, never a client-selected root."""
    git = config.get('GIT_WORKDIR')
    if not git:
        raise LibraryError('Git工作目录未设置')
    base = Path(git).resolve()
    if os.path.isabs(repository):
        try:
            repository = Path(repository).relative_to(base).as_posix()
        except ValueError:
            raise LibraryError('Git仓库不在工作目录内', 403) from None
        if repository == '.':
            repository = ''
    repo = resolve({'ROOT_DIR': str(base)}, repository, kind='directory')
    if os.path.isabs(relative):
        try:
            relative = Path(relative).relative_to(repo).as_posix()
        except ValueError:
            raise LibraryError('文件不在Git仓库内', 403) from None
    nested = '/'.join(parts(repository) + parts(relative))
    target = resolve({'ROOT_DIR': str(base)}, nested, kind='file')
    library = config.get('ROOT_DIR')
    if library and target.is_relative_to(Path(library).resolve()):
        return resolve(config, target.relative_to(Path(library).resolve()).as_posix(), kind='file', write=write)
    return target
