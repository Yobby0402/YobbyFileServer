"""Bounded, versioned access to CAD files in the configured file library."""
from contextlib import nullcontext
import hashlib
import os
from pathlib import Path
import tempfile
from . import file_library
from .design_locks import file_commit_lock

MAX_FILE_BYTES = 64 * 1024 * 1024
OPEN_EXTENSIONS = {'.sc', '.step', '.stp'}
RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL'} | {
    f'{prefix}{number}' for prefix in ('COM', 'LPT') for number in range(1, 10)
}


class CadFileError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def library(config):
    raw = config.get('ROOT_DIR')
    if not raw or not Path(raw).is_dir():
        raise CadFileError('文件库不可用', 409)
    root = Path(raw).resolve()
    key = os.path.normcase(str(root))
    if config.get('FILE_LIBRARY_POLICY') is not None:
        key += '\0' + config['FILE_LIBRARY_POLICY']['id']
    identity = hashlib.sha256(key.encode()).hexdigest()
    return root, identity


def _checked_name(relative, directory, extensions):
    if not isinstance(relative, str) or (not relative and not directory):
        raise CadFileError('请选择文件路径')
    parts = relative.split('/') if relative else []
    for part in parts:
        if (not part or part in {'.', '..'} or part[-1:] in {' ', '.'}
                or any(ord(char) < 32 or char in '\\:*?"<>|' for char in part)
                or part.split('.')[0].upper() in RESERVED_NAMES):
            raise CadFileError('文件路径无效')
    if not directory and Path(relative).suffix.lower() not in extensions:
        raise CadFileError('不支持此文件类型')
    return parts


def resolve_library(config, relative, *, directory=False, extensions=OPEN_EXTENSIONS,
                    write=False, missing=False, allow_missing_parent=False):
    _checked_name(relative, directory, extensions)
    path = file_library.resolve(config, relative, kind='directory' if directory else 'file',
                                write=write, missing=missing)
    if not directory and not allow_missing_parent and not path.parent.is_dir():
        raise CadFileError('保存目录不存在', 404)
    return path


def library_directories(config, relative, directory):
    for child in file_library.children(config, relative, directory):
        if child.is_dir():
            name = '/'.join(filter(None, (relative, child.name)))
            try:
                _checked_name(name, True, OPEN_EXTENSIONS)
            except CadFileError:
                continue
            yield child.name


def resolve(root, relative, *, directory=False, extensions=OPEN_EXTENSIONS, allow_missing_parent=False):
    parts = _checked_name(relative, directory, extensions)
    path = root.joinpath(*parts)
    try:
        path.resolve().relative_to(root)
    except ValueError:
        raise CadFileError('路径超出文件库') from None
    if directory:
        if not path.is_dir():
            raise CadFileError('目录不存在', 404)
    elif not allow_missing_parent and not path.parent.is_dir():
        raise CadFileError('保存目录不存在', 404)
    elif path.exists() and not path.is_file():
        raise CadFileError('路径不是普通文件')
    return path


def read(path, *, verify_open=None, max_bytes=MAX_FILE_BYTES):
    with file_commit_lock(path.parent):  # On Windows an open reader could otherwise prevent atomic replacement.
        return _snapshot(path, verify_open, max_bytes)


def _snapshot(path, verify_open, max_bytes):
    try:
        with path.open('rb') as source:
            if verify_open:
                verify_open(source)
            stat = os.fstat(source.fileno())
            if max_bytes is not None and stat.st_size > max_bytes:
                raise CadFileError('文件超过 64 MiB 限制', 413)
            data = source.read(-1 if max_bytes is None else max_bytes + 1)
    except FileNotFoundError:
        raise CadFileError('文件已移动或删除', 404) from None
    if max_bytes is not None and len(data) > max_bytes:
        raise CadFileError('文件超过 64 MiB 限制', 413)
    stamp = f'{stat.st_dev}:{stat.st_ino}:{stat.st_mtime_ns}:'.encode()
    return data, hashlib.sha256(stamp + data).hexdigest()


def save(path, data, expected):
    if path.suffix.lower() != '.sc':
        raise CadFileError('请另存为 .sc 设计，保留来源文件')
    return save_versioned(path, data, expected)


def save_versioned(path, data, expected, *, commit_guard=nullcontext, verify_open=None, max_bytes=MAX_FILE_BYTES):
    if not data:
        raise CadFileError('设计内容为空')
    if max_bytes is not None and len(data) > max_bytes:
        raise CadFileError('文件超过 64 MiB 限制', 413)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.cad-')
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        with file_commit_lock(path.parent):
            exists = path.exists()
            current = _snapshot(path, verify_open, max_bytes)[1] if exists else 'new'
            if expected != current:
                raise CadFileError('文件已修改、移动或删除，请另存为', 409)
            with commit_guard():
                if exists:
                    os.replace(temporary, path)
                else:
                    try:
                        if os.name == 'nt':
                            os.rename(temporary, path)  # On Windows rename never replaces an existing destination.
                        else:
                            os.link(temporary, path)
                            os.unlink(temporary)
                    except FileExistsError:
                        raise CadFileError('同名文件已存在，请另存为', 409) from None
            return _snapshot(path, verify_open, max_bytes)[1], not exists
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
