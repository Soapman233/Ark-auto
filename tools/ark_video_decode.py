"""Bounded offline sampling of a single local recording. No URL-based decoder API."""
from contextlib import ExitStack
from math import floor, isfinite
import json
import os
from pathlib import Path
import re
from struct import Struct
import subprocess
import sys
from threading import Event, Thread
from time import monotonic

_FORMATS = {".mp4": "mov", ".mov": "mov", ".m4v": "mov", ".avi": "avi",
            ".mkv": "matroska", ".webm": "matroska"}
_MAX_SECONDS = 4 * 3600
_MAX_PIXELS = 4096 * 2304
_MAX_SOURCE = 1_728_000
_MAX_ACTIVE = 7200  # excludes time yielded to the consumer
_PACKET = Struct("<iI")  # frame number or control code, followed by its timestamp or argument
_END, _PING, _ERROR = -1, -2, -3


def _require(ok, message="无法完整解码本地录像。"):
    if not ok:
        raise ValueError(message)


def _validate(fps, start, end, crop, max_frames):
    def numeric(v, limit):
        return type(v) in (int, float) and 0 <= v <= limit and isfinite(v)

    _require(numeric(fps, 120) and fps > 0, "采样帧率须大于 0 且不超过 120。")
    _require(numeric(start, _MAX_SECONDS) and start < _MAX_SECONDS
             and (end is None or numeric(end, _MAX_SECONDS) and start < end), "录像起止秒数无效。")
    _require(type(max_frames) is int and 1 <= max_frames <= 20000, "采样上限须在 1 到 20000 之间。")
    if crop is not None:
        _require(type(crop) is tuple and len(crop) == 4 and all(type(v) is int and 0 <= v <= 4096 for v in crop)
                 and crop[2] > 0 and crop[2] * 9 == crop[3] * 16, "裁切区域须为原图内的横向 16:9 矩形。")


def _source(path, stack):
    """Resolve no links. Pin ancestors and the selected file until the iterator closes."""
    if __package__:
        from .desktop_supply_review import pin
    else:
        from desktop_supply_review import pin
    message = "只接受本地普通录像文件，不能使用链接、共享盘或播放列表。"
    _require(isinstance(path, (str, os.PathLike)), message)
    raw = os.fspath(path)
    _require(isinstance(raw, str) and raw and not raw.startswith(("\\", "//"))
             and not re.search(r'[\x00-\x1f<>?"|*]', raw), message)
    p = Path(raw)
    _require(not (p.drive and not p.is_absolute()) and ".." not in p.parts
             and all(":" not in part and not part.endswith((".", " ")) for part in p.parts[bool(p.anchor):]),
             message)
    p = p.absolute()
    fmt = _FORMATS.get(p.suffix.lower())
    _require(fmt is not None, message)
    if os.name == "nt":
        import ctypes
        reserved = getattr(os.path, "isreserved", lambda s: Path(s).is_reserved())
        _require(re.fullmatch(r"[A-Za-z]:", p.drive) and not any(map(reserved, p.parts[1:]))
                 and ctypes.windll.kernel32.GetDriveTypeW(p.anchor) in (2, 3, 6), message)
    for folder in reversed(p.parents):
        if folder != Path(p.anchor):
            pin(stack, folder, True)
    pin(stack, p, False)
    source = stack.enter_context(p.open("rb", buffering=0))
    initial = os.fstat(source.fileno())
    size = initial.st_size
    _require(64 <= size <= 64 * 1024**3, "录像为空或超过 64 GiB。")
    head = source.read(4096)
    source.seek(0)
    if fmt == "avi":
        valid = (head[:4] == b"RIFF" and head[8:16] == b"AVI LIST"
                 and 48 <= int.from_bytes(head[4:8], "little") <= size - 8)
    elif fmt == "mov":
        valid = head[4:8] == b"ftyp" and 16 <= int.from_bytes(head[:4], "big") <= size
    else:
        tag = b"\x42\x82\x84webm" if p.suffix.lower() == ".webm" else b"\x42\x82\x88matroska"
        valid = head.startswith(b"\x1aE\xdf\xa3") and tag in head
    _require(valid, "录像容器头与扩展名不符或文件已损坏。")

    def unchanged():
        try:
            info, current = os.fstat(source.fileno()), p.lstat()
        except OSError as exc:
            raise ValueError("录像在读取期间发生变化。") from exc
        _require(os.path.samestat(info, current) and info.st_size == size
                 and info.st_mtime_ns == initial.st_mtime_ns and not p.is_symlink(), "录像在读取期间发生变化。")

    unchanged()
    return fmt, source, unchanged


def _options(fmt):
    # OpenCV's Windows FFmpeg plugin can read the environment before Python's
    # os.environ updates. Use a fresh interpreter and an already open stream.
    names = {"mov": "mov,mp4,m4a,3gp,3g2,mj2", "avi": "avi", "matroska": "matroska,webm"}
    options = (f"protocol_whitelist;none|input_format;{fmt}|format_whitelist;{names[fmt]}"
               f"|probesize;8388608|analyzeduration;5000000|max_pixels;{_MAX_PIXELS}")
    if fmt == "mov":
        options += "|enable_drefs;0|use_absolute_path;0"
    return options


def _stream(proc, unchanged, maximum, cancel=None):
    import numpy as np
    done = Event()
    deadline = None

    def watchdog():
        while not done.wait(.5):
            limit = deadline
            if limit is not None and monotonic() > limit and deadline == limit:
                (cancel or proc.kill)()
                return

    thread = Thread(target=watchdog, daemon=True)
    thread.start()
    last = stamp = -1
    count = 0
    limit = monotonic() + _MAX_ACTIVE
    try:
        while True:
            _require(monotonic() < limit, "录像解码超过两小时，请缩短区间。")
            deadline = min(limit, monotonic() + 30)
            header = proc.stdout.read(_PACKET.size)
            _require(len(header) == _PACKET.size, "录像解码超时、异常退出或文件损坏。")
            idx, ms = _PACKET.unpack(header)
            if idx == _PING:
                unchanged()
                continue
            if idx == _ERROR:
                _require(0 < ms <= 512)
                raise ValueError(proc.stdout.read(ms).decode("utf8", errors="replace"))
            if idx == _END:
                _require(count == ms and count > 0 and proc.wait(timeout=5) == 0)
                unchanged()
                return
            _require(last < idx < _MAX_SOURCE and stamp < ms <= _MAX_SECONDS * 1000 and count < maximum)
            frame = np.empty((720, 1280, 3), dtype=np.uint8)
            _require(proc.stdout.readinto(frame) == frame.nbytes)
            deadline = None  # Recognition or a paused consumer is not a stalled decoder.
            unchanged()
            last, stamp = idx, ms
            count += 1
            paused = monotonic()
            yield idx, ms, frame
            limit += monotonic() - paused
    finally:
        done.set()
        thread.join()


def iter_frames(path, *, fps=2.0, start=0.0, end=None, crop=None, max_frames=20000):
    """Yield (zero-based source index, source timestamp ms, 1280x720 uint8 BGR).

    Sample the first available frame at or after each tick in [start, end).
    Never duplicate a frame. Crop is (x, y, width, height) in raw source pixels.
    A limit breach or invalid recording raises ValueError. Only normal exhaustion
    confirms completion. Close the generator if abandoning an import early.
    """
    _validate(fps, start, end, crop, max_frames)
    with ExitStack() as stack:
        try:
            fmt, source, unchanged = _source(path, stack)
        except OSError as exc:
            raise ValueError("无法读取本地录像。") from exc
        job_name, abort = _job(stack)
        args = json.dumps([job_name, fmt, fps, start, end, crop, max_frames])
        env = dict(os.environ, OPENCV_FFMPEG_CAPTURE_OPTIONS=_options(fmt), OPENBLAS_NUM_THREADS="1",
                   OPENCV_FOR_THREADS_NUM="1", OPENCV_IO_MAX_IMAGE_PIXELS=str(_MAX_PIXELS))
        command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--decode", args]
        with subprocess.Popen(command, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            def cancel():
                if abort:
                    abort()
                    try:
                        proc.wait(timeout=1)
                        return
                    except subprocess.TimeoutExpired:
                        pass
                proc.kill()

            try:
                yield from _stream(proc, unchanged, max_frames, cancel)
            finally:
                if proc.poll() is None:
                    cancel()


def _job(stack):
    """Keep the sole job handle in the reader, including for venv launcher children."""
    if os.name != "nt":
        return None, None
    import ctypes as c
    from ctypes import wintypes as w
    from secrets import token_hex

    class Limits(c.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("cpuTimes", c.c_int64*2), ("flags", w.DWORD),
                    ("workingSet", c.c_size_t*2), ("processes", w.DWORD),
                    ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD),
                    ("ioCounters", c.c_uint64*6), ("processMemory", c.c_size_t),
                    ("remaining", c.c_size_t*3)]

    name = "Local\\ArkAutoVideo-" + token_hex(16)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    c.set_last_error(0)
    job = w.HANDLE(kernel.CreateJobObjectW(None, name))
    _require(job, "无法创建独立的解码作业。")
    stack.callback(kernel.CloseHandle, job)
    _require(c.get_last_error() != 183)  # ERROR_ALREADY_EXISTS
    params = Limits(flags=0x2100, processMemory=2 * 1024**3)  # kill on close, process memory
    _require(kernel.SetInformationJobObject(job, 9, c.byref(params), c.sizeof(params)),
             "无法限制解码器内存。")
    return name, lambda: kernel.TerminateJobObject(job, 1)


def _join_job(name):
    if os.name != "nt":
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if soft == resource.RLIM_INFINITY or soft > 2 * 1024**3:
            resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, hard))
        return
    import ctypes as c
    from ctypes import wintypes as w
    kernel = c.windll.kernel32
    kernel.OpenJobObjectW.restype = w.HANDLE
    _require(re.fullmatch(r"Local\\ArkAutoVideo-[0-9a-f]{32}", name))
    job = w.HANDLE(kernel.OpenJobObjectW(1, False, name))  # JOB_OBJECT_ASSIGN_PROCESS
    _require(job)
    try:
        _require(kernel.AssignProcessToJobObject(job, w.HANDLE(-1)), "无法隔离解码器。")
    finally:
        kernel.CloseHandle(job)


def use_local_vision():
    # The project's portable test interpreter uses the sibling vision environment.
    # An isolated child cannot inherit that in-process sys.path addition. Resolve
    # only the known local development pair, never a path from the recording.
    local = Path(__file__).resolve().parents[1] / ".runtime"
    packages = str(local / "vision-env/Lib/site-packages")
    if Path(sys.executable).resolve() == local / "ark-full/ArkHarness/runtime/python.exe" and packages not in sys.path:
        sys.path.append(packages)


def _decode(job_name, fmt, fps, start, end, crop, maximum):
    _require(os.getenv("OPENCV_FFMPEG_CAPTURE_OPTIONS") == _options(fmt) and sys.stdin.buffer.seekable())
    _validate(fps, start, end, None if crop is None else tuple(crop), maximum)
    _join_job(job_name)
    use_local_vision()
    import cv2
    import numpy as np
    stream = sys.stdout.buffer
    cap = cv2.VideoCapture()
    try:
        # Explicit FFmpeg only, no fallback to filename or camera backends.
        params = [cv2.CAP_PROP_N_THREADS, 2, cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000,
                  cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000]
        _require(cap.open(sys.stdin.buffer, cv2.CAP_FFMPEG, params), "无法打开本地录像容器。")
        _require(cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0))
        w, h = (int(cap.get(prop)) for prop in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
        _require(0 < w <= 4096 and 0 < h <= 4096 and w*h <= _MAX_PIXELS, "录像分辨率超出限制。")
        x, y, width, height = crop or (0, 0, w, h)
        _require(width*9 == height*16 and x+width <= w and y+height <= h,
                 "请指定原图内横向 16:9 的游戏区域。")
        source_rate, total = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
        _require(0 < source_rate <= 240 and 0 < total <= _MAX_SOURCE and total.is_integer()
                 and total/source_rate <= _MAX_SECONDS, "录像帧率、帧数或时长无效。")
        _require(start < total/source_rate and (end is None or end <= total/source_rate + .001),
                 "采样区间超出录像时长。")
        previous, sent, tick = -1, 0, 0
        ping = monotonic()
        for index in range(int(total)):
            _require(cap.grab() and cap.get(cv2.CAP_PROP_POS_FRAMES) == index + 1)
            pts = cap.get(cv2.CAP_PROP_POS_MSEC)
            _require(0 <= pts < _MAX_SECONDS*1000 and round(pts) > previous, "录像时间戳缺失或倒退。")
            previous = round(pts)
            if end is not None and pts + 1e-6 >= end*1000:
                break
            if monotonic() - ping >= 5:
                stream.write(_PACKET.pack(_PING, index))
                stream.flush()
                ping = monotonic()
            if pts + 1e-6 < (start + tick/fps)*1000:
                continue
            _require(sent < maximum, "超过采样帧数上限，请缩短区间或降低帧率。")
            _require(cap.get(cv2.CAP_PROP_FRAME_WIDTH) == w and cap.get(cv2.CAP_PROP_FRAME_HEIGHT) == h)
            ok, image = cap.retrieve()
            _require(ok and image is not None and image.shape == (h, w, 3) and image.dtype == np.uint8)
            region = image[y:y+height, x:x+width]
            method = cv2.INTER_AREA if width >= 1280 else cv2.INTER_LINEAR
            bgr = cv2.resize(region, (1280, 720), interpolation=method)
            stream.write(_PACKET.pack(index, previous))
            stream.write(memoryview(bgr).cast("B"))
            stream.flush()
            sent += 1
            tick = max(tick+1, floor((pts/1000-start)*fps+1e-9)+1)
            ping = monotonic()
        else:
            _require(not cap.grab(), "录像声明的帧数与实际帧数不符。")
        _require(sent > 0, "采样区间没有可用画面。")
    finally:
        cap.release()
    stream.write(_PACKET.pack(_END, sent))
    stream.flush()


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--decode":
    try:
        _decode(*json.loads(sys.argv[2]))
    except Exception as error:
        message = str(error) if isinstance(error, ValueError) else "无法解码录像，请检查视频和 OpenCV FFmpeg 支持。"
        payload = message.encode("utf8")[:512]
        sys.stdout.buffer.write(_PACKET.pack(_ERROR, len(payload)) + payload)
        sys.stdout.buffer.flush()
        raise SystemExit(1)
