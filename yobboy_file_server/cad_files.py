"""Bounded, versioned access to CAD files in the configured file library."""
import hashlib
import os
from pathlib import Path
import tempfile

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
    identity = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()
    return root, identity


def resolve(root, relative, *, directory=False):
    if not isinstance(relative, str) or (not relative and not directory):
        raise CadFileError('请选择文件路径')
    parts = relative.split('/') if relative else []
    for part in parts:
        if (not part or part in {'.', '..'} or part[-1:] in {' ', '.'}
                or any(ord(char) < 32 or char in '\\:*?"<>|' for char in part)
                or part.split('.')[0].upper() in RESERVED_NAMES):
            raise CadFileError('文件路径无效')
    path = root.joinpath(*parts)
    try:
        path.resolve().relative_to(root)
    except ValueError:
        raise CadFileError('路径超出文件库') from None
    if directory:
        if not path.is_dir():
            raise CadFileError('目录不存在', 404)
    elif path.suffix.lower() not in OPEN_EXTENSIONS:
        raise CadFileError('仅支持 .sc、.step 和 .stp 文件')
    elif not path.parent.is_dir():
        raise CadFileError('保存目录不存在', 404)
    elif path.exists() and not path.is_file():
        raise CadFileError('路径不是普通文件')
    return path


def read(path):
    try:
        with path.open('rb') as source:
            stat = os.fstat(source.fileno())
            if stat.st_size > MAX_FILE_BYTES:
                raise CadFileError('文件超过 64 MiB 限制', 413)
            data = source.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        raise CadFileError('文件已移动或删除', 404) from None
    if len(data) > MAX_FILE_BYTES:
        raise CadFileError('文件超过 64 MiB 限制', 413)
    stamp = f'{stat.st_dev}:{stat.st_ino}:{stat.st_mtime_ns}:'.encode()
    return data, hashlib.sha256(stamp + data).hexdigest()


def save(path, data, expected):
    if path.suffix.lower() != '.sc':
        raise CadFileError('请另存为 .sc 设计，保留来源文件')
    if not data:
        raise CadFileError('设计内容为空')
    if len(data) > MAX_FILE_BYTES:
        raise CadFileError('文件超过 64 MiB 限制', 413)
    exists = path.exists()
    actual = read(path)[1] if exists else 'new'
    if not expected or expected != actual:
        raise CadFileError('文件已修改、移动或删除，请另存为', 409)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.cad-')
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        current = read(path)[1] if path.exists() else 'new'
        if current != actual:
            raise CadFileError('文件在保存期间发生变化，请另存为', 409)
        if exists:
            os.replace(temporary, path)
        else:
            try:
                os.link(temporary, path)
            except FileExistsError:
                raise CadFileError('同名文件已存在，请另存为', 409) from None
        return read(path)[1], not exists
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
