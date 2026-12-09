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


def read_policy(filename):
    if not filename:
        return None
    with open(filename, encoding='utf-8-sig') as policy_file:
        policy = json.load(policy_file)
    if (not isinstance(policy, dict) or not isinstance(policy.get('id'), str) or not policy['id'].strip()
            or not isinstance(policy.get('entries'), dict)
            or not all(parts(name) == [name] and kind in ('file', 'directory')
                       for name, kind in policy['entries'].items())
            or not isinstance(policy.get('legacy_shares', {}), dict)):
        raise ValueError('Invalid YFS file-library policy')
    return policy


def validate_mounts(config):
    """Fail closed on a selective Docker deployment with unexpected mounts."""
    policy = config.get('FILE_LIBRARY_POLICY')
    if policy is None:
        return
    root = Path(config['ROOT_DIR']).resolve()
    expected = {root: 'ro', **{root / name: 'rw' if kind == 'directory' else 'ro'
                               for name, kind in policy['entries'].items()}}
    mounts = {}
    with open('/proc/self/mountinfo', encoding='utf-8') as mountinfo:
        for line in mountinfo:
            _, _, _, _, escaped, flags, *_ = line.split()
            mount = Path(re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), escaped))
            if mount.is_relative_to(root):
                if mount in mounts:
                    raise RuntimeError('Overlapping YFS file-library mount')
                mounts[mount] = flags.split(',')[0]
    if mounts != expected or {child.name for child in root.iterdir()} != policy['entries'].keys():
        raise RuntimeError('YFS file-library mounts do not match the approved layout')
    for name, kind in policy['entries'].items():
        resolve(config, name, kind=kind)


def writable(config, relative):
    policy = config.get('FILE_LIBRARY_POLICY')
    items = parts(relative)
    return policy is None or bool(items and policy['entries'].get(items[0]) == 'directory')


def children(config, relative, directory):
    for entry in directory.iterdir():
        try:
            yield resolve(config, '/'.join(filter(None, (relative, entry.name))))
        except LibraryError:
            continue


def resolve(config, relative='', *, kind=None, write=False, missing=False):
    items = parts(relative)
    policy = config.get('FILE_LIBRARY_POLICY')
    entries = policy['entries'] if policy is not None else None
    top_kind = entries.get(items[0]) if entries is not None and items else None
    if entries is not None:
        if write and not writable(config, relative):
            raise LibraryError('文件库根目录为只读', 403)
        if items and (top_kind is None or (len(items) > 1 and top_kind != 'directory')):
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
