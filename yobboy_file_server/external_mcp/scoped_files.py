"""Pin the parent used for I/O and verify the opened file itself, not just its pathname."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import stat

from .. import cad_files

FORMATS = {'.drawio', '.sc'}


def checked(root, relative, *, directory=False, formats=FORMATS):
    path = cad_files.resolve(root, relative, directory=directory, extensions=formats)
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        try:
            st = current.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (stat.S_ISREG(st.st_mode) and st.st_nlink > 1)):
            raise ValueError('授权目录内不跟随文件或目录链接')
    return path


if os.name == 'nt':
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetFinalPathNameByHandleW.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    def win_path(handle):
        buf = ctypes.create_unicode_buffer(32768)
        n = kernel.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        if not 0 < n < len(buf):
            raise OSError('无法核对已打开的文件')
        raw = buf.value.removeprefix('\\\\?\\')
        return Path('\\\\' + raw[4:] if raw.startswith('UNC\\') else raw)


@contextmanager
def anchored(directory):
    """Use a handle-backed location for the duration of enumeration or atomic publication."""
    with ExitStack() as stack:
        if os.name == 'nt':
            # No DELETE sharing: a directory component cannot be renamed out from under the final replace.
            for part in [*reversed(directory.parents), directory]:
                if part == Path(part.anchor):
                    continue
                handle = kernel.CreateFileW(str(part), 0x80, 3, None, 3, 0x02200000, None)
                if handle == ctypes.c_void_p(-1).value:
                    raise OSError('无法锁定授权目录')
                stack.callback(kernel.CloseHandle, handle)
                if win_path(handle) != part or part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError('目录位置已变化')
            yield directory
        else:
            # The Linux executable/test host exposes the pinned directory via procfs. Fail closed elsewhere.
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            pinned = Path(f'/proc/self/fd/{fd}')
            if pinned.resolve(strict=True) != directory:
                raise ValueError('无法固定授权目录')
            yield pinned
            if pinned.resolve(strict=True) != directory:
                raise ValueError('授权目录位置已变化')


def verify_handle(expected):
    def verify(source):
        fd = source.fileno()
        info = os.fstat(fd)
        actual = win_path(msvcrt.get_osfhandle(fd)) if os.name == 'nt' else Path(f'/proc/self/fd/{fd}').resolve(strict=True)
        if actual != expected or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('文件位置或类型已变化')
    return verify
