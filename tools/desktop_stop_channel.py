"""Session-local Windows stop event. The worker can only wait, never set or reset it."""
import re
import threading


def event_name(req):
    session, nonce = req.get("session"), req.get("stopChannel")
    if (not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", session)
            or not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce)):
        raise ValueError("本局停止通道标识无效，未接管")
    return "Local\\ArkAuto.Stop." + session + "." + nonce


class StopChannel:
    def __init__(self, req):
        import ctypes
        from ctypes import wintypes
        import _winapi
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        api.OpenEventW.restype = wintypes.HANDLE
        self._lock = threading.Lock()
        self._handle = api.OpenEventW(_winapi.SYNCHRONIZE, False, event_name(req))
        if not self._handle:
            raise OSError("无法连接本局停止通道，未接管")

    def signaled(self):
        import _winapi
        with self._lock:
            if self._handle is None:
                raise OSError("本局停止通道已关闭")
            result = _winapi.WaitForSingleObject(self._handle, 0)
            if result == _winapi.WAIT_TIMEOUT:
                return False
            if result != _winapi.WAIT_OBJECT_0:
                raise OSError("无法核对本局停止信号")
            return True

    def close(self):
        import _winapi
        with self._lock:
            if self._handle is not None:
                _winapi.CloseHandle(self._handle)
                self._handle = None
