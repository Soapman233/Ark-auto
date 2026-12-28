"""Offline, one-Hz HUD samples for an unrotated, full-frame 1920x872 recording.

The middle strip and outer HUD controls have different anchors. The joins
discard terrain; these images must not be used for board or supply coordinates.
"""
from argparse import ArgumentParser
from contextlib import ExitStack, closing
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

# Isolated child (-I) does not inherit the caller's sys.path.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_video_decode as decoder

if __name__ == "__main__":
    decoder.use_local_vision()

LAYOUT = "wide-1920x872-v1"


def _align(raw):
    import cv2
    import numpy as np
    decoder._require(raw.shape == (872, 1920, 3) and raw.dtype == np.uint8)
    # Round 1920 * 720 / 872 once. Preserve the left edge, center, right edge.
    strip = cv2.resize(raw, (1585, 720), interpolation=cv2.INTER_AREA)
    out = strip[:, 152:1432].copy()
    out[:, :144] = strip[:, :144]
    out[:, 1088:] = strip[:, 1393:]
    return out


def _decode(job_name, fmt):
    """Restricted worker, fixed one-Hz cadence and no caller-supplied crops."""
    require = decoder._require
    require(fmt in decoder._FORMATS.values() and sys.stdin.buffer.seekable()
            and os.getenv("OPENCV_FFMPEG_CAPTURE_OPTIONS") == decoder._options(fmt))
    decoder._join_job(job_name)
    import cv2
    cv2.setNumThreads(1)
    cap = cv2.VideoCapture()
    stream = sys.stdout.buffer

    def geometry():
        require(cap.get(cv2.CAP_PROP_FRAME_WIDTH) == 1920 and cap.get(cv2.CAP_PROP_FRAME_HEIGHT) == 872
                and cap.get(cv2.CAP_PROP_ORIENTATION_META) == 0,
                "此模式仅接受未旋转的 1920×872 超宽录像。")

    try:
        params = [cv2.CAP_PROP_N_THREADS, 2, cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000,
                  cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000]
        require(cap.open(sys.stdin.buffer, cv2.CAP_FFMPEG, params))
        require(cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0))
        geometry()
        fps, count = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
        require(0 < fps <= 240 and 0 < count <= decoder._MAX_SOURCE and count.is_integer()
                and count / fps <= decoder._MAX_SECONDS)
        last, sent, ping = -1, 0, monotonic()
        for i in range(int(count)):
            require(cap.grab() and cap.get(cv2.CAP_PROP_POS_FRAMES) == i+1)
            pts = cap.get(cv2.CAP_PROP_POS_MSEC)
            require(0 <= pts < decoder._MAX_SECONDS*1000 and round(pts) > last, "录像时间戳无效。")
            last = round(pts)
            if monotonic()-ping >= 5:
                stream.write(decoder._PACKET.pack(decoder._PING, i))
                stream.flush()
                ping = monotonic()
            if pts+1e-6 < sent*1000:
                continue
            require(sent < decoder._MAX_SECONDS and 0 <= last-sent*1000 < 100, "录像缺秒或采样延迟过高。")
            geometry()
            ok, image = cap.retrieve()
            require(ok and image is not None)
            frame = _align(image)
            stream.write(decoder._PACKET.pack(i, last))
            stream.write(memoryview(frame).cast("B"))
            stream.flush()
            sent += 1
            ping = monotonic()
        require(sent > 0 and not cap.grab(), "录像声明的帧数与实际帧数不符。")
    finally:
        cap.release()
    stream.write(decoder._PACKET.pack(decoder._END, sent))
    stream.flush()


def _frames(handle, fmt, stable):
    """Reuse the local decoder's job, memory limits, packet validation and watchdog."""
    with ExitStack() as stack:
        job, abort = decoder._job(stack)
        env = dict(os.environ, OPENCV_FFMPEG_CAPTURE_OPTIONS=decoder._options(fmt), OPENBLAS_NUM_THREADS="1",
                   OPENCV_FOR_THREADS_NUM="1", OPENCV_IO_MAX_IMAGE_PIXELS=str(decoder._MAX_PIXELS))
        command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                   "--decode", json.dumps([job, fmt])]
        handle.seek(0)
        with subprocess.Popen(command, stdin=handle, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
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
                yield from decoder._stream(proc, stable, decoder._MAX_SECONDS, cancel)
            finally:
                if proc.poll() is None:
                    cancel()


def _entries(handle, fmt, stable):
    import cv2
    from ark_supply_vision import panel_cues
    previous = -1
    with closing(_frames(handle, fmt, stable)) as frames:
        for n, (idx, ms, image) in enumerate(frames):
            decoder._require(type(idx) is int and previous < idx < decoder._MAX_SOURCE and type(ms) is int
                             and n < decoder._MAX_SECONDS and 0 <= ms-n*1000 < 100, "超宽采样时序无效。")
            previous = idx
            mint, border = panel_cues(image)  # Legacy audit fields only. Never infer supply geometry.
            ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 94])
            decoder._require(ok)
            data = jpg.tobytes()
            row = dict(seconds=n, index=idx, ms=ms, mint=bool(mint), border=bool(border),
                       sha256=sha256(data).hexdigest())
            # Keep the exact byte layout of the original reviewed Windows batch.
            yield row, (json.dumps(row)+"\r\n").encode(), data


def _destination(root, cid, stack):
    from ark_supply_video import identifier, need
    from desktop_supply_review import pin
    name = identifier(cid)
    root = Path(root)
    need(not str(root).startswith(("\\", "//")) and ".." not in root.parts
         and not (root.drive and not root.is_absolute()), "请指定本机目录。")
    root = root.absolute()
    if os.name == "nt":
        import ctypes
        need(ctypes.windll.kernel32.GetDriveTypeW(root.anchor) in (2, 3, 6), "请指定本机目录。")
    for folder in (*reversed(root.parents), root):
        if folder != Path(root.anchor):
            folder.mkdir(exist_ok=True)
            pin(stack, folder, True)
    dest = root/name
    need(not os.path.lexists(dest), "已有同名批次或未完成目录，请勿覆盖。")
    return dest


def sample(root, video, cid):
    """Publish only a completed local HUD batch. Never resume or overwrite an old one."""
    from ark_supply_video import encoded, need, read
    with ExitStack() as stack:
        dest = _destination(root, cid, stack)
        fmt, handle, stable = decoder._source(video, stack)
        digest = file_digest(handle, "sha256").hexdigest()
        stable()
        tmp = stack.enter_context(TemporaryDirectory(dir=dest.parent, prefix=".joint-wide-"))
        stage = Path(tmp)/"frames"
        stage.mkdir()
        count = hints = 0
        index = sha256()
        with closing(_entries(handle, fmt, stable)) as entries, (stage/"index.jsonl").open("xb") as fp:
            for row, line, data in entries:
                image = stage/f"{count:05}.jpg"
                with image.open("xb") as out:
                    need(out.write(data) == len(data))
                need(sha256(read(image)).hexdigest() == row["sha256"])
                need(fp.write(line) == len(line))
                index.update(line)
                hints += int(row["mint"] or row["border"])
                count += 1
        need(count and sha256(read(stage/"index.jsonl")).digest() == index.digest())
        info = dict(cid=dest.name, sourceSha=digest, samples=count, lastMs=row["ms"], hints=hints,
                    indexSha=index.hexdigest(), layout=LAYOUT, hudOnly=True, canClick=False)
        (stage/"done.json").write_bytes(encoded(info))
        stable()
        need(not os.path.lexists(dest), "已有同名批次，请勿覆盖。")
        stage.rename(dest)
        return info


def main():
    parser = ArgumentParser(description="仅适合 1920×872 无旋转全屏录像，拼接结果仅用于 HUD 标注")
    parser.add_argument("task", choices=["sample"])
    parser.add_argument("root", type=Path)
    parser.add_argument("video", type=Path)
    parser.add_argument("cid")
    args = parser.parse_args()
    print(json.dumps(sample(args.root, args.video, args.cid), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--decode":
        try:
            _decode(*json.loads(sys.argv[2]))
        except Exception as error:
            msg = str(error) if isinstance(error, ValueError) else "无法解码超宽录像。"
            payload = msg.encode("utf8")[:512]
            sys.stdout.buffer.write(decoder._PACKET.pack(decoder._ERROR, len(payload)) + payload)
            sys.stdout.buffer.flush()
            raise SystemExit(1)
    else:
        main()
