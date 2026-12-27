"""Process identity and single active desktop task on Windows. No device I/O."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path


def created_at(handle):
    """Windows UTC FILETIME, kept as an integer across the C# / Python boundary."""
    times = [wintypes.FILETIME() for _ in range(4)]
    get_times = ctypes.WinDLL("kernel32", use_last_error=True).GetProcessTimes
    get_times.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    get_times.restype = wintypes.BOOL
    if not get_times(handle, *(ctypes.byref(t) for t in times)):
        raise ctypes.WinError(ctypes.get_last_error())
    return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime


@contextmanager
def exclusive(path, *, existing=False):
    """FileShare.None for the life of this handle. Never unlink another process's lock."""
    import _winapi
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    # OPEN_EXISTING for legacy files. OPEN_ALWAYS for this worker's own files.
    handle = create(str(path), 0x80000000 if existing else 0xc0000000, 0, None,
                    3 if existing else 4, 0x80, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


def user_root():
    base = Path(os.environ.get("LOCALAPPDATA", ""))
    if not base.is_absolute():
        raise RuntimeError("未能定位用户任务锁，未开始接管")
    return base / "ArkAuto"


def previous_locks(home, root):
    """Known layouts from builds that only held a lock under their own root."""
    packs = home / "packs"
    if packs.is_dir():
        for folder in packs.iterdir():
            if len(folder.name) == 16 and all(c in "0123456789abcdefABCDEF" for c in folder.name):
                yield folder / "runs/desktop/worker.lock"
    project = root.parent.parent if root.parent.name.lower() == "dist" else root
    yield project / "runs/desktop/worker.lock"
    for folder in (project / "dist").glob("ArkAuto-*-win-x64"):
        yield folder / "runs/desktop/worker.lock"


def claim(stack, runs, root):
    """Acquire all leases before arming the worker, including old cached packages."""
    home = user_root()
    try:
        home.mkdir(parents=True, exist_ok=True)
        local = runs / "worker.lock"
        stack.enter_context(exclusive(home / "worker.lock"))
        stack.enter_context(exclusive(local))
        for path in set(previous_locks(home, root)) - {local}:
            if path.is_file():
                stack.enter_context(exclusive(path, existing=True))
    except OSError as exc:
        if exc.winerror in (32, 33):
            raise RuntimeError("另一任务仍在运行，请先停止旧版任务并退出原窗口，再重新读取本局") from exc
        raise RuntimeError("无法核对控制任务锁，已停止接管，请检查本机运行目录") from exc
