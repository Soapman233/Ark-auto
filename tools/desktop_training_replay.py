"""Read-only replay of MuMu introductory guides and standard joint controls.

Only read existing screenshots. No account, command construction, input, network
or production worker imports. Save labels, never raw chat, names or guide text.
"""
from pathlib import Path
import json
import os
import sys
import time
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
KIT = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / ".runtime/ark-full/ArkHarness"
FRAMES = ROOT / ".runtime/trial10"
sys.path.insert(0,str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
from desktop_training import inspect, for_client


def replay():
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.pipeline import JOCR
    from harness.screen.native import OfflineController
    from harness.screen.capture import recognize

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    ctrl = OfflineController(np.zeros((720,1280,3), dtype=np.uint8))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource,ctrl)
    rows = []
    for series in ("training034", "joint034"):
        for file in sorted(FRAMES.glob(series+"-*.png")):
            with Image.open(file) as im:
                if im.width*9 != im.height*16:
                    continue
                image = np.asarray(im.convert("RGB").resize((1280,720), Image.Resampling.BILINEAR))[:,:,::-1].copy()
            def ocr(roi, single):
                return recognize(tasker,image,JOCR(roi=roi,only_rec=single))
            start = time.perf_counter()
            obs = inspect(image, ocr)
            client = for_client(obs)
            if client:
                assert client["ready"] is False and not client["known"] and not client["owned"]
                assert client["mode"] in ("training", None)
            rows.append(dict(frame=file.stem, **obs, ms=round((time.perf_counter()-start)*1000,1)))
    return rows


def summary(rows):
    # joint034-mode is a capture of the selected training option, BEFORE the
    # player switched to standard. Its recording prefix is not a mode label.
    menu = {"joint034-mode","training034-select","training034-confirm"}
    series = {s:Counter(r["kind"] for r in rows if r["frame"].startswith(s)) for s in ("training034","joint034")}
    return dict(live=False, deviceInputs=0, frames=len(rows), groups=series,
                guides=Counter(r["guide"] for r in rows if r.get("guide")),
                roundHud=Counter(str(r["round"]) for r in rows if r.get("round")),
                crossMode=[r["frame"] for r in rows if
                           ((r["kind"] == "trainingMenu") != (r["frame"] in menu))
                           or (r["frame"].startswith("joint034") and r["kind"] in ("trainingHud","trainingGuide"))
                           or (r["frame"].startswith("training034") and r["kind"]=="joint")])


if __name__ == "__main__":
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    sys.path.insert(0,str(KIT))
    os.chdir(KIT)
    rows = replay()
    stats = summary(rows)
    print(json.dumps(stats,ensure_ascii=False))
    folder = ROOT / "runs/desktop/assessment038"
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"training-replay.json").write_text(json.dumps(dict(**stats,rows=rows),indent=2)+"\n",encoding="utf8")
    by_frame = {r["frame"]:r for r in rows}
    assert not stats["crossMode"]
    assert len(rows) == 113
    for n in range(1,43):
        case = by_frame["training034-f"+str(n)]
        assert case["kind"] in ("trainingGuide","trainingHud") and case.get("phase") in (
            "briefing", "selection", "squad", "preparation"), case
    assert by_frame["training034-f45"]["kind"] == "exitPrompt"
    assert by_frame["training034-status"]["kind"] == "interrupted" and by_frame["training034-status"]["training"]
    assert by_frame["training034-r1b"]["guide"] == "refresh" and by_frame["training034-r1b"]["round"] == 2
    assert all(by_frame["training034-"+k]["guide"] == v for k,v in
               (("f4","briefing"), ("f36","trait"), ("f39","bench"), ("f41","deploy")))
    assert all(by_frame["joint034-"+k]["kind"] == "joint" for k in ("mid3","r4mid","clear"))
