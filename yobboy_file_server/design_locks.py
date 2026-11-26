"""Serialize short commit points across the GUI and cooperating file-server processes."""
from contextlib import contextmanager
import hashlib
import os

if os.name == 'nt':
    import ctypes
    from ctypes import wintypes
    _kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    _kernel.CreateMutexW.restype = wintypes.HANDLE
    _kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _kernel.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)


@contextmanager
def windows_mutex(key):
    name = 'Global\\YobboyDesign-' + hashlib.sha256(key.encode()).hexdigest()
    lock = _kernel.CreateMutexW(None, False, name)
    if not lock:
        raise OSError('无法取得设计服务锁')
    try:
        if _kernel.WaitForSingleObject(lock, 8000) not in (0, 0x80):  # signaled or abandoned
            raise OSError('设计服务正在提交，请稍后重试')
        try:
            yield
        finally:
            _kernel.ReleaseMutex(lock)
    finally:
        _kernel.CloseHandle(lock)


@contextmanager
def file_commit_lock(directory):
    if os.name == 'nt':
        with windows_mutex('files:' + os.path.normcase(str(directory.resolve()))):
            yield
    else:
        import fcntl
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)
