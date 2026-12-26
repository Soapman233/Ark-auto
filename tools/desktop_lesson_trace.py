"""Read-only, local first-deployment evidence. No input or device connection.

--search uses the separate offline OpenCV environment for archive discovery.
Other commands use the portable ArkHarness Python. Detection does not prove
the route actually taken by a human or by the game.
"""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / ".runtime/trial10"
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
OUT = ROOT / "runs/desktop/assessment047/lesson-trace"
SIZE = (1280,720)


def save(report,name):
    OUT.mkdir(parents=True,exist_ok=True)
    dest = OUT / name
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(dest)


def geometry():
    """Compare camera projections. This cannot reconstruct a historical input."""
    calib = KIT/"calib"
    map_data = json.loads((calib/"board.m01.json").read_bytes())
    stage = json.loads((KIT/"data/catalog-newsim.json").read_bytes())["raw"]["stages"][map_data["stageId"]]
    hand = json.loads((calib/"hand.json").read_bytes())
    if map_data["groundGeometry"]!="board.json" or hand["imageSize"]!=list(SIZE):
        raise ValueError("Unrecognized coordinate calibration")
    board = json.loads((calib/"board.json").read_bytes())
    target = (10,4)
    points = {}
    for view in ("shopExpanded","drag"):
        if map_data["views"][view]["heightCorrection"]:
            raise ValueError("Check for a height change")
        points[view] = {(r,c):[round(x),round(y)] for r,c,x,y in board["views"][view]["groundCenters"]
                        if [r,c] in stage["deployTiles"]["normal"]["melee"]}
    def nearest(p,view):
        return list(min(points[view],key=lambda k:sum((a-b)**2 for a,b in zip(p,points[view][k]))))
    source = hand["centersByView"]["shopExpanded"][9]
    candidates = dict(hand=source,shopExpanded=points["shopExpanded"][target],drag=points["drag"][target])
    return dict(offline=True,deviceInputs=0,archivedInputsKnown=False,stage=map_data["stageId"],
                normalized1280x720=candidates,display1920x1080Approximate={name:[x*1.5 for x in point]
                       for name,point in candidates.items()},target=list(target),
                expandedPointInDrag=nearest(candidates["shopExpanded"],"drag"),
                dragPointInExpanded=nearest(candidates["drag"],"shopExpanded"))


def search():
    """Find leads across local play screenshots. Confirm leads with Maa separately."""
    import cv2
    import numpy as np
    cv2.setNumThreads(1)
    paths = [
        ROOT / f".runtime/{key}" for key in
        ("trial10","court-mumu-01","live-steps","ladder","ark-full/ArkHarness/logs",
         "ark-kit","ArkHarness","mumu-samples")]
    paths.append(ROOT/"runs/desktop")
    def read(file):
        return cv2.imdecode(np.frombuffer(file.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)
    images = KIT/"resource/image/deploy"
    cancel = [read(images / f) for f in ("facing-cancel.png","facing-cancel-alt.png")]
    sell = read(images / "drag-sell-icon.png")
    def score(region,template):
        result = cv2.matchTemplate(region,template,cv2.TM_CCOEFF_NORMED)
        return float(result.max())
    found = []
    seen = set()
    written = Counter()
    for path in paths:
        for folder, subdirs, names in os.walk(path):
            subdirs[:] = [d for d in subdirs if not d.startswith(("pack-smoke-",".previous-"))]
            for n in names:
                frame = Path(folder)/n
                if frame.suffix.lower() not in (".jpg",".jpeg",".png",".bmp",".webp") or frame.stat().st_size<40000:
                    continue
                digest = sha256(frame.read_bytes()).hexdigest()
                if digest in seen:
                    continue
                seen.add(digest)
                im = read(frame)
                if im is None or abs(im.shape[1]/im.shape[0]-16/9)>.05 or im.shape[1]<560:
                    continue
                written[str(path.relative_to(ROOT))] += 1
                norm = cv2.resize(im,SIZE,interpolation=cv2.INTER_LINEAR)
                best = max(score(norm[40:540,200:1080],t) for t in cancel)
                drag = score(norm[548:599,1163:1213],sell)
                found.append(dict(path=frame.relative_to(ROOT).as_posix(),sha256=digest,
                                  cancel=round(best,5),sell=round(drag,5)))
    leads = [f for f in found if f["cancel"]>=.69 or f["sell"]>=.8]
    top = {k:sorted(found,key=lambda x:-x[k])[:8] for k in ("cancel","sell")}
    report = dict(offline=True, deviceInputs=0, method="grayscale discovery only",
                  uniqueFrames=sum(written.values()), watched=written, leads=leads, top=top)
    save(report,"discovery.json")
    print("frames",sum(written.values()),"leads",len(leads),"highest",top["cancel"][0],top["sell"][0])


def native():
    """Separate real gesture-state controls from deployment outcome images."""
    if Path(sys.executable).resolve().parent != KIT/"runtime":
        raise SystemExit("Use ArkHarness portable Python --frames")
    sys.path[:0] = [str(APP/"tools"),str(KIT)]
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    os.chdir(KIT)
    import numpy as np
    from PIL import Image
    from maa.custom_recognition import CustomRecognition
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.define import LoggingLevelEnum
    from harness.screen.native import Frame, OfflineController
    from harness.screen.deploy import DeployRecognition, facing_outline_center
    from harness.screen.session import run

    class Probe(CustomRecognition):
        def analyze(self,context,argv):
            frame = Frame(context,argv.image)
            sell = frame.hit("Screen.DragIcon")
            anchor = deploy.facing_anchor(frame)
            center = facing_outline_center(frame.image,anchor) if anchor else None
            flag = frame.hit("Scene.DirectionPicker")
            info = dict(sellIcon=sell,anchor=anchor,diamondCenter=center,directionPicker=flag,
                        round=frame.text("Round.Number"),rest=frame.hit("Rest.Text"))
            gray = argv.image.copy()
            roi = gray[548:599,1163:1213].astype("float32")
            gray[548:599,1163:1213] = np.rint(roi @ np.array([.114,.587,.299]))[:,:,None].astype("uint8")
            info.update(grayIcon=Frame(context,gray).hit("Screen.DragIcon"),
                        drag=frame.hit("Screen.Drag"),sellText=frame.text("Board.SellText")=="拖拽至此售出")
            if info["drag"]:
                info.update(name=frame.text("Board.CarriedName"))
            self.result = info
            return self.AnalyzeResult((0,0,1,1),{})

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource,deploy,probe = Resource(),DeployRecognition(),Probe()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    assert resource.register_custom_recognition("ArkReadScreen",probe)
    ctrl = OfflineController(np.zeros((720,1280,3),dtype=np.uint8))
    tasker=Tasker()
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    assert tasker.bind(resource,ctrl)

    def observe(path):
        with Image.open(path) as raw:
            img = raw.convert("RGB").resize(SIZE,Image.Resampling.BILINEAR)
            ctrl.image=np.asarray(img)[:,:,::-1].copy()
        probe.result=None
        run(tasker,"ReadScreen")
        if probe.result is None:
            raise RuntimeError("Offline recognition failed")
        return dict(path=path.relative_to(ROOT).as_posix(),sha256=sha256(path.read_bytes()).hexdigest(),
                    rawSize=raw.size, **probe.result)

    training = [observe(ARCHIVE/f"training034-{name}") for name in
                ("f40.png","f41.png","f42.png","f43.png.small.jpg","drag.png","f43.png","r1b.png")]
    discovery = json.loads((OUT/"discovery.json").read_text("utf8"))
    controls=[]
    for item in discovery["leads"]:
        path = (ROOT/item["path"]).resolve()
        if not path.is_relative_to(ROOT) or sha256(path.read_bytes()).hexdigest()!=item["sha256"]:
            raise ValueError("Unverified archived image")
        controls.append(observe(path))
    all_pickers = [r for r in controls if r["directionPicker"] and r["diamondCenter"]]
    same_cell = [r for r in all_pickers if max(abs(u-v) for u,v in zip((553,365),r["diamondCenter"]))<=35]
    return dict(offline=True,deviceInputs=0,uniqueDiscoveryFrames=discovery["uniqueFrames"],
                nativeLeads=len(controls),positivePickers=len(all_pickers),
                pickersAlsoShowingSellIcon=sum(r["sellIcon"] for r in all_pickers),
                pickersWithGrayTemplate=sum(r["grayIcon"] for r in all_pickers),
                pickersWithDragText=sum(r["sellText"] for r in all_pickers),
                pickersReportingDrag=sum(r["drag"] for r in all_pickers),
                sameCoordinateControls=[r["path"] for r in same_cell],training=training,
                trainingGestureStateFrames=sum(r["drag"] or r["directionPicker"] for r in training),
                controls=controls)


if __name__ == "__main__":
    args,sys.argv = sys.argv[1:],sys.argv[:1]
    if args==["--search"]:
        search()
    elif args==["--frames"]:
        report=native()
        save(report,"native.json")
        save(geometry(),"geometry.json")
        print({k:v for k,v in report.items() if k not in ("training","controls")})
    elif not args:
        save(geometry(),"geometry.json")
    else:
        raise SystemExit("Pass --search (OpenCV) or --frames (ArkHarness)")
