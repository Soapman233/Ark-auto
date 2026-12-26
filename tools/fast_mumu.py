"""Low latency capture for the calibrated MuMu 0 instance.

Keep one FastDevice for a session. MuMu's renderer is read-only here. ADB
still verifies the foreground package and delivers every gesture exactly once.
The optional command line benchmark never sends input or saves screenshots.
"""
import argparse
import ctypes as ct
import json
import math
import ladder_adb
import struct
import subprocess
import time
import weakref

import cv2 as cv
import numpy as np

import field
import mumu_io as io
from mumu_io import Paused


SIZE = (1920, 1080)
VIEW = (1280, 720)
SUPPORTED = (SIZE, VIEW)
_FOREGROUND = 'dumpsys activity activities'


def _shell(command):
    return ladder_adb.shell(field.SERIAL, command)


def _bgr(raw, flip):
    image = cv.cvtColor(raw, cv.COLOR_RGBA2BGR)
    if flip:
        image = cv.flip(image, 0)
    return image if image.shape[:2] == VIEW[::-1] else cv.resize(image, VIEW, interpolation=cv.INTER_AREA)


class _Renderer:
    """MuMu renderer IPC, same pixel format as MAA Controller/MumuExtras.cpp."""
    def __init__(self):
        info = json.loads(field.run(field.MANAGER, 'info', '-v', '0').decode('utf-8-sig'))
        root = field.MANAGER.parents[1]
        version = info['android_version']
        if version not in ('12.0', '15.0') or str(info['index']) != '0':
            raise ValueError('未识别的 MuMu 版本或实例')
        path = root / 'nx_device' / version / 'shell/sdk/external_renderer_ipc.dll'
        if not path.is_absolute():
            raise ValueError('MuMu 安装路径无效')
        self.lib = lib = ct.CDLL(str(path))
        intp = ct.POINTER(ct.c_int)
        lib.nemu_connect.argtypes = [ct.c_wchar_p, ct.c_int]
        lib.nemu_disconnect.argtypes = [ct.c_int]
        lib.nemu_disconnect.restype = None
        lib.nemu_get_display_id.argtypes = [ct.c_int, ct.c_char_p, ct.c_int]
        lib.nemu_capture_display.argtypes = [ct.c_int, ct.c_int, ct.c_int, intp, intp, ct.c_void_p]
        self.handle = lib.nemu_connect(str(root), 0)
        if self.handle <= 0:
            raise OSError('MuMu 截图接口未就绪')
        self.close = weakref.finalize(self, lib.nemu_disconnect, self.handle)
        try:
            # ADB input goes to display 0. Do not capture an app clone on another display.
            if lib.nemu_get_display_id(self.handle, field.PACKAGE.encode(), 0) != 0:
                raise OSError('MuMu 显示编号与 ADB 不匹配')
            self.size = self._capture(0, None)
            self.buf = np.empty((*self.size[::-1], 4), dtype=np.uint8)
        except Exception:
            self.close()
            raise

    def _capture(self, length, ptr):
        w, h = ct.c_int(), ct.c_int()
        rc = self.lib.nemu_capture_display(self.handle, 0, length, w, h, ptr)
        size = w.value, h.value
        if rc or size not in SUPPORTED or (length and size != self.size):
            raise OSError('MuMu 截图失败或尺寸变化')
        return size

    def read(self):
        self._capture(self.buf.nbytes, self.buf.ctypes.data)
        return _bgr(self.buf, flip=True)


def _raw_size(data):
    if len(data) < 12:
        raise ValueError('ADB 画面头部缺失')
    w, h, fmt = struct.unpack_from('<III', data)
    if (w, h) not in SUPPORTED or fmt != 1:
        raise ValueError('ADB 原始画面格式不匹配')
    return w, h


def _raw_frame(data):
    w, h = _raw_size(data)
    n = w * h * 4
    offset = len(data) - n
    if offset not in (12, 16):
        raise ValueError('ADB 原始画面格式不匹配')
    raw = np.frombuffer(data, np.uint8, offset=offset).reshape(h, w, 4)
    return _bgr(raw, flip=False)


def _blank(im):
    return im is None or im.shape != (720, 1280, 3) or im[::8, ::8].std() < 2


class FastDevice(io.Device):
    def __init__(self, *, renderer=True):
        super().__init__()
        self._closed = False
        self._renderer = None
        self._pending = False
        self._changed_at = self._stamp = 0
        self._direct = ladder_adb.local_server()
        self.backend = 'adb-raw'
        self.guard()
        if renderer:
            try:
                self._renderer = _Renderer()
                self.backend = 'mumu-ipc'
            except (OSError, AttributeError, KeyError, ValueError, RuntimeError, subprocess.TimeoutExpired):
                pass

    def _stop(self):
        if self._closed or io.STOP.exists():
            raise Paused('已停止实机输入')

    def guard(self):
        self._stop()
        if self._direct:
            try:
                top = _shell(_FOREGROUND)
            except OSError:
                # Only this read-only probe can be retried with adb.exe.
                self._direct = False
            else:
                active = [line for line in top.splitlines() if b'topResumedActivity=' in line]
                if len(active) != 1 or b' ' + field.PACKAGE.encode() + b'/' not in active[0]:
                    raise Paused('官服明日方舟不在前台，已停止')
                return
        field.foreground()

    def _drop_renderer(self):
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None

    def close(self):
        self._closed = True
        self._drop_renderer()

    def _bind_size(self, size):
        if size not in SUPPORTED or (self.size and self.size != size):
            self._stamp = 0
            raise Paused('画面尺寸未知或已变化，请重新连接设备')
        self.size = size

    def _adb_frame(self):
        try:
            data = field.adb('exec-out', 'screencap')
            frame = _raw_frame(data)
            self.backend = 'adb-raw'
            if not _blank(frame):
                self._bind_size(_raw_size(data))
                return frame
        except Paused:
            raise
        except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired):
            pass
        frame, w, h = field.normalized(field.adb('exec-out', 'screencap', '-p'))
        self.backend = 'adb-png'
        self._bind_size((w,h))
        if _blank(frame):
            raise Paused('未校准的分辨率或黑屏')
        return frame

    def _frame(self):
        if self._renderer is not None:
            try:
                image = self._renderer.read()
            except OSError:
                image = None
            if not _blank(image):
                self._bind_size(self._renderer.size)
                stamp = time.monotonic()
                if self.im is None or not np.array_equal(self.im, image):
                    self._changed_at = stamp
                elif self._pending or stamp - self._changed_at > 1.0:
                    # Verify unexpected identical frames against a separate capture path.
                    check = self._adb_frame()
                    self._changed_at = time.monotonic()
                    # A small updated price or confirmation label is significant
                    # even though its full-frame mean difference is nearly zero.
                    if not np.array_equal(check, image):
                        self._drop_renderer()
                        return check
                    image = check
                self.backend = 'mumu-ipc'
                return image
            self._drop_renderer()
        return self._adb_frame()

    def read(self, save=True):
        self._stamp = 0
        self.guard()
        start = time.monotonic()
        frame = self._frame()
        self.guard()
        self._stop()
        if time.monotonic() - start > 2:
            raise Paused('取帧耗时过长，请重新采集')
        self.im = frame
        self.key = str(time.time_ns() // 1_000_000)
        if save:
            # Encode once. check.png and the per-step evidence are the same pixels.
            ok, png = cv.imencode('.png', frame, [cv.IMWRITE_PNG_COMPRESSION, 1])
            if not ok:
                raise Paused('截图存档失败')
            (io.OUT / (self.key + '.png')).write_bytes(png)
            (io.ROOT / '.runtime/check.png').write_bytes(png)
        self._pending = False
        self._stamp = start
        return frame

    def act(self, coords, wait=.47, reason=''):
        self.guard()
        if self.im is None or self.size not in SUPPORTED or self._pending or not self._stamp or time.monotonic() - self._stamp > 4:
            raise Paused('执行前必须重新获取画面')
        if len(coords) not in (2, 5) or not math.isfinite(wait) or wait < 0:
            raise ValueError('输入格式错误')
        for x, y in zip(coords[:4:2], coords[1:4:2]):
            if not (0 < x < 1280 and 0 < y < 720) or (x < 100 and y < 115):
                raise Paused('坐标超出操作区')
        args = ['tap' if len(coords) == 2 else 'swipe',
                *(str(round(float(z)*self.size[i%2]/VIEW[i%2])) for i,z in enumerate(coords[:4]))]
        if len(coords) == 5:
            if not isinstance(coords[4], int) or not 1 <= coords[4] <= 1500:
                raise ValueError('滑动时长无效')
            args.append(str(coords[4]))
        before = self.key
        self.log(before=before, gesture=coords, reason=reason)
        self._stop()
        self._pending = True
        start = time.perf_counter()
        try:
            if self._direct:
                _shell('input ' + ' '.join(args))
            else:
                field.adb('shell', 'input', *args)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            raise Paused('手势结果不确定，不重试，请核实画面') from exc
        sent = time.perf_counter()
        time.sleep(wait)
        capture = time.perf_counter()
        image = self.read()
        self.log(before=before, after=self.key, backend=self.backend, inputMs=round(1000*(sent-start), 2),
                 captureMs=round(1000*(time.perf_counter()-capture), 2))
        return image


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='MuMu 只读截图测速，不点击或保存画面')
    parser.add_argument('--samples', type=int, default=20, choices=range(1, 101), metavar='1-100')
    args = parser.parse_args()
    dev = FastDevice()
    try:
        dev.read(save=False)
        times = []
        for _ in range(args.samples):
            start = time.perf_counter()
            dev.read(save=False)
            times.append(1000*(time.perf_counter()-start))
        print(json.dumps(dict(backend=dev.backend, samples=len(times),
                              p50Ms=round(np.median(times), 2), p95Ms=round(np.percentile(times, 95), 2))))
    finally:
        dev.close()
