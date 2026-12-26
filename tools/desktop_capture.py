"""Bind MaaFramework's optional MuMu capture to the selected loopback instance.

Only the capture channel changes. Input stays on the same guarded ADB address.
The benchmark runs no navigation or gesture pipeline.
"""
import json
from pathlib import Path
import subprocess

ROOTS = (Path("C:/MuMu"), Path("C:/Program Files/Netease/MuMu"))


def matches(info, token):
    return (isinstance(info, dict) and str(info.get("index")) == "0"
            and info.get("adb_host_ip") == "127.0.0.1" and type(info.get("adb_port")) is int
            and 0 < info["adb_port"] <= 65535 and token == "127.0.0.1:" + str(info["adb_port"])
            and info.get("android_version") in ("12.0", "15.0")
            and info.get("error_code") == 0 and info.get("is_android_started") is True
            and info.get("is_process_started") is True and info.get("player_state") == "start_finished")


def renderer(token):
    import ladder_adb
    if not ladder_adb.local_server() or not isinstance(token, str) or not token.startswith("127.0.0.1:"):
        return None
    for root in ROOTS:
        manager = root / "nx_main/MuMuManager.exe"
        if not manager.is_file() or manager.resolve() != manager:
            continue
        try:
            data = subprocess.check_output([str(manager), "info", "-v", "0"], timeout=2.5,
                                           stderr=subprocess.DEVNULL,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            info = json.loads(data.decode("utf-8-sig"))
            if not matches(info, token):
                continue
            dll = root / "nx_device" / info["android_version"] / "shell/sdk/external_renderer_ipc.dll"
            if dll.is_file() and dll.resolve() == dll:
                return root
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return None


def pin_capture_library(root):
    # A second controller may release the renderer while native finalizers
    # still need it. Hold one reference for the lifetime of this worker.
    import ctypes
    if root not in ROOTS:
        raise ValueError("Unexpected MuMu directory")
    handles = []
    for version in ("12.0", "15.0"):
        dll = root / "nx_device" / version / "shell/sdk/external_renderer_ipc.dll"
        if dll.is_file() and dll.resolve() == dll:
            handles.append(ctypes.WinDLL(str(dll)))
    if not handles:
        raise OSError("MuMu renderer unavailable")
    return handles


def benchmark():
    import sys
    import time
    from statistics import median
    import math
    import numpy as np
    tools = Path(__file__).resolve().parent
    kit = tools.parent / ".runtime/ark-full/ArkHarness"
    sys.path[:0] = [str(tools), str(kit)]
    from desktop_probe import find_adb
    import ladder_adb
    from harness.screen.capture import configure_tasker, connect, capture
    serial = "127.0.0.1:16384"
    adb = find_adb()
    root = renderer(serial)
    if root is None:
        raise RuntimeError("No verified MuMu 0 for this address")
    path = tools.parent / "runs/desktop/capture034"
    path.mkdir(exist_ok=True, parents=True)
    configure_tasker(path)
    def check():
        top = [x for x in ladder_adb.foreground(adb, serial).splitlines() if b"topResumedActivity=" in x]
        if len(top) != 1 or b" com.hypergryph.arknights/" not in top[0]:
            raise RuntimeError("Game not foreground")
    check()
    handles = pin_capture_library(root)
    controllers = [connect(adb, serial, mumu=x) for x in (None, root)]
    samples = [[], []]
    deltas = []
    for _ in range(12):
        check()
        frames = []
        for device, times in zip(controllers, samples):
            start = time.perf_counter()
            frame = capture(device)
            times.append(round(1000 * (time.perf_counter()-start), 2))
            if frame.std() < 3:
                raise RuntimeError("Empty frame")
            frames.append(frame[::4, ::4].astype(np.int16))
        deltas.append(round(float(np.abs(frames[0]-frames[1]).mean()), 3))
    del device
    controllers.clear()
    def timing(values):
        return dict(n=len(values), medianMs=round(median(values), 2),
                    p95Ms=sorted(values)[math.ceil(len(values)*.95)-1], samples=values)
    result = dict(adb=timing(samples[0]), muMu=timing(samples[1]), pairedPixelMAE=deltas)
    (path/"timings.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print(json.dumps(result))


if __name__ == "__main__":
    benchmark()
