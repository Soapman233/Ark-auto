"""Opt-in 45 s MuMu 0 sample for manual review. No tap, launch or attach commands."""
from contextlib import ExitStack
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
from threading import Event, Thread
import time
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_probe import ROOT, existing_adb, find_adb

SERIAL = "127.0.0.1:16384"
DURATION = 45
INTERVAL = .5
MAX_BYTES = 128 * 1024 * 1024
FOCUS = ("shell", "dumpsys", "window")
FRAME = ("exec-out", "screencap", "-p")
APP = b"com.hypergryph.arknights/"


def foreground(data):
    lines = [line.strip() for line in data.splitlines() if line.strip().startswith(b"mCurrentFocus=")]
    if len(lines) != 1 or not lines[0].startswith(b"mCurrentFocus=Window{"):
        return None
    match = re.fullmatch(rb"mCurrentFocus=Window\{([a-fA-F0-9]+)\s+u0\s+([^ }\r\n]+)\}", lines[0])
    return match.group(1) if match and match.group(2).startswith(APP) else None


class LocalReader:
    def __init__(self):
        self.path = find_adb()
        self.env = {k: v for k, v in os.environ.items() if k not in
                    ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_PORT", "ANDROID_ADB_SERVER_ADDRESS")}

    def __call__(self, args):
        if args not in (FOCUS, FRAME):
            raise ValueError("只读采样不支持此命令。")
        if SERIAL not in existing_adb():
            raise RuntimeError("未找到已连接的 MuMu 0 号机。采样不会启动或连接模拟器。")
        try:
            job = subprocess.run([str(self.path), "-s", SERIAL, *args], env=self.env, capture_output=True,
                                 timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("读取模拟器失败，采样已停止。") from exc
        if job.returncode:
            raise RuntimeError("读取模拟器失败，采样已停止。")
        return job.stdout


def stamp(marker):
    try:
        st = marker.lstat()
        return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size, st.st_nlink
    except FileNotFoundError:
        return None


def handoff_check(marker, runs, session):
    """Bind before asking the parent to verify its original StopPermit identity."""
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", session):
        raise ValueError("无法核实交接任务编号。")
    directory = runs / session
    if not directory.is_dir() or directory.resolve(strict=True) != directory.absolute():
        raise ValueError("无法核实交接任务目录。")
    identity = directory.stat()
    def signature():
        before = stamp(marker)
        if before is None:
            return None
        st = marker.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 65536
                or getattr(st, "st_file_attributes", 0) & 0x400):
            raise InterruptedError("无法核实交接停止标记。")
        with marker.open("rb") as src:
            content = src.read(65537)
            if not os.path.samestat(st, os.fstat(src.fileno())) or len(content) != st.st_size or stamp(marker) != before:
                raise InterruptedError("交接停止标记已变化。")
        return before, sha256(content).digest()

    original = signature()
    blockers = [directory / name for name in ("STOP", "prior-stop", "prior-stop.superseded")]

    def verify():
        if (signature() != original or not os.path.samestat(identity, directory.lstat())
                or any(stamp(path) is not None for path in blockers)):
            raise InterruptedError("交接期间停止标记或任务发生变化，已停止。")
    verify()
    return verify


def validated_size(data, *, decode=True):
    """Verify transport and, before capture commits, the pixels review will require."""
    from PIL import Image
    if not 0 < len(data) <= 12 * 1024 * 1024 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("截图格式异常，已停止。")
    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            w,h = image.size
            if w * 9 != h * 16 or not 640 <= w <= 3840 or image.is_animated:
                raise ValueError("仅采集横屏 16:9 的静态游戏画面。")
            if image.mode not in ("RGB", "RGBA") or "transparency" in image.info:
                raise ValueError("截图颜色格式或透明度异常，采样已停止。")
            image.verify()
        # verify() only checks the PNG chunks. A valid CRC can still hide a
        # broken pixel stream. Never let one bad read invalidate a saved prefix.
        if decode:
            with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
                image.load()
                if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255,255):
                    raise ValueError("截图含透明像素，采样已停止。")
    except (OSError, SyntaxError, Image.DecompressionBombError, OverflowError,
            struct.error, zlib.error) as exc:
        raise ValueError("截图损坏，采样已停止。") from exc
    return (w,h)


def capture_tag(sample, handoff_sha):
    """Local consistency only. This tag cannot establish a game, turn or permission."""
    return sha256(f"ArkAuto.supply.v1\0{sample}\0{handoff_sha or 'manual'}".encode()).hexdigest()


def _commit_frame(log, line, target, data):
    """Commit one read in a new, private sample folder. Keep any valid prefix on I/O failure."""
    checkpoint = log.tell()
    pending = None
    try:
        if target is not None:
            path = target.with_suffix(".part")
            with path.open("xb") as image:
                pending = path
                if image.write(data) != len(data):
                    raise OSError("截图写入不完整。")
        if log.write(line) != len(line):
            raise OSError("采样记录写入不完整。")
        log.flush()
        if pending is not None:
            if os.path.lexists(target):
                raise FileExistsError(target)
            pending.rename(target)
            pending = None
    except OSError:
        # The log is exclusive and unbuffered. Never trim a prior committed row.
        log.truncate(checkpoint)
        raise
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def collect(folder, marker, source, cancelled, report, *, clock=time.monotonic, guard=None,
            handoff_session=None):
    """Persist only after a second foreground check. Incomplete samples never count as games."""
    handoff_sha = None
    if handoff_session is not None:
        if guard is None or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", handoff_session):
            raise ValueError("无法核实交接任务编号。")
        # Keep the original task ID out of the portable record.
        handoff_sha = sha256(f"ArkAuto.handoff.v1\0{folder.name}\0{handoff_session}".encode()).hexdigest()
    tag = capture_tag(folder.name, handoff_sha)
    timeline = sha256()
    original = stamp(marker)
    started = clock()
    saved = total = reads = recorded = 0
    window = size = previous = name = None

    def check():
        if guard is not None:
            guard()
        if cancelled.is_set() or stamp(marker) != original:
            raise InterruptedError("采样已停止。")
        if clock() >= started + DURATION:
            raise TimeoutError

    def focus():
        check()
        current = foreground(source(FOCUS))
        if not current or window is not None and current != window:
            raise RuntimeError("无法确认原明日方舟官服窗口仍在前台，采样已停止。")
        return current

    def status(finished, message):
        return dict(finished=finished, message=message, readOnly=True, verifiedLive=False, deviceInputs=0,
                    elapsedMs=int(1000 * (clock()-started)), saved=saved, bytes=total, reads=reads, recorded=recorded)

    message = "采样时间已到。"
    with (folder / "frames.jsonl").open("xb", buffering=0) as log:
        try:
            while reads < int(DURATION / INTERVAL):
                tick = clock()
                window = focus()
                check()
                data = source(FRAME)
                received = clock()
                reads += 1
                focus()
                shape = validated_size(data)
                if size and size != shape:
                    raise RuntimeError("游戏分辨率已变化，采样已停止。")
                size = shape
                digest = sha256(data).hexdigest()
                check()
                changed = previous != digest
                if changed:
                    if total + len(data) > MAX_BYTES:
                        message = "已达到本次采样容量上限。"
                        break
                    name = f"frame-{saved:03d}.png"
                row = dict(index=reads, file=name, captureTag=tag, startMs=int(1000*(tick-started)),
                           readMs=int(1000*(received-started)), sha256=digest, size=size)
                # Hash the exact bytes committed, including repeated reads.
                line = (json.dumps(row)+"\n").encode("utf8")
                _commit_frame(log, line, folder / name if changed else None, data)
                if changed:
                    total += len(data)
                    saved += 1
                    previous = digest
                timeline.update(line)
                recorded += 1
                report(status(False, "只读采样中"))
                cancelled.wait(max(0,min(started+DURATION,tick+INTERVAL)-clock()))
        except TimeoutError:
            pass
        except (OSError, RuntimeError, ValueError) as exc:
            message = str(exc) if isinstance(exc, (InterruptedError, RuntimeError, ValueError)) else "采样读写失败，已停止。"
    result = status(True, message)
    result["provenance"] = dict(version=1, handoffSha256=handoff_sha, timelineSha256=timeline.hexdigest())
    with (folder / "sample.json").open("x", encoding="utf8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    return result


def emit(row):
    # A parent that exits closes both pipes. Buffered stdout would then
    # flush again during interpreter shutdown, obscuring the clean stop.
    pending = (json.dumps(row, ensure_ascii=False)+"\n").encode("utf8")
    while pending:
        try:
            count = os.write(sys.stdout.fileno(), pending)
        except OSError:
            count = 0
        if not count:
            if row.get("finished"):
                return
            raise InterruptedError("控制窗口已退出，采样已停止。")
        pending = pending[count:]


def confirmation(read, timeout=5):
    approved = Event()
    cancelled = Event()
    def listen():
        try:
            if read() != b"1":
                return
            approved.set()
            read()
        finally:
            cancelled.set()
            approved.set()
    Thread(target=listen, daemon=True).start()
    if not approved.wait(timeout) or cancelled.is_set():
        raise ValueError("未确认采样或窗口已关闭。")
    return cancelled


def main():
    from desktop_control import claim
    auto = len(sys.argv) == 4 and sys.argv[2] == "--handoff"
    if (not auto and len(sys.argv) != 2) or not re.fullmatch(r"[a-f0-9]{32}", sys.argv[1]):
        raise ValueError("本次采样标识无效。")
    def read():
        return os.read(sys.stdin.fileno(), 1)
    cancelled = None if auto else confirmation(read)
    runs = ROOT / "runs/desktop"
    runs.mkdir(exist_ok=True, parents=True)
    marker = ROOT / ".runtime/STOP-MUMU"
    with ExitStack() as stack:
        claim(stack, runs, ROOT)
        guard = None
        session = sys.argv[3] if auto else None
        if auto:
            guard = handoff_check(marker, runs, session)
            emit(dict(awaitingPermit=True, session=session, sample=sys.argv[1]))
            cancelled = confirmation(read)
            guard()
        folder = runs / "supply-samples" / sys.argv[1]
        folder.mkdir(parents=True, exist_ok=False)
        emit(collect(folder, marker, LocalReader(), cancelled, emit, guard=guard, handoff_session=session))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError) as exc:
        emit(dict(finished=True, saved=0, message=str(exc) if not isinstance(exc, OSError)
                  else "无法启动采样，请检查目录权限。"))
