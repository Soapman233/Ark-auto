"""Local camera geometry controls. No gesture is inferred from an image match."""
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path.insert(0,str(APP/"tools"))
import desktop_lesson_view as view


def load(name,method="BILINEAR"):
    import numpy as np
    from PIL import Image
    file = ROOT/name if name.endswith(".png") else ROOT/".runtime/trial10"/(name+".png")
    with Image.open(file) as source:
        assert source.width*9 == source.height*16
        return np.asarray(source.convert("RGB").resize(
            (1280,720),getattr(Image.Resampling,method)))[:,:,::-1].copy()


class ViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = load("training034-f42")
        cls.normal = load("joint034-clear")
        cls.expanded = load("training034-drag")

    def test_distinct_landmarks_and_aligned_pair(self):
        self.assertEqual(view.camera(self.before,self.normal),"drag")
        self.assertEqual(view.camera(self.before,self.expanded),"shopExpanded")
        self.assertIsNone(view.camera(self.normal,self.before))
        self.assertIsNone(view.camera(self.expanded,self.normal))

    def test_missing_or_stale_reference(self):
        import numpy as np
        for bad in (None,[],self.before[:400],self.before[...,0],self.before[...,::-1],
                    self.before.astype(np.float32), np.zeros_like(self.before)):
            with self.subTest(kind=type(bad).__name__):
                self.assertIsNone(view.camera(bad,self.normal))
                self.assertIsNone(view.camera(self.before,bad))
        self.assertIsNone(view.camera(self.before,self.before))
        self.assertIsNone(view.camera(self.before,self.before.copy()))

    def test_incomplete_frame_or_lost_marker(self):
        for y,x,h,w in ((469,910,26,26),(238,572,77,137),(344,365,45,55)):
            source=self.before.copy()
            source[y:y+h,x:x+w]=0
            self.assertIsNone(view.camera(source,self.normal))
        for y,x,h,w in ((298,600,100,80),(298,684,100,88),(344,365,45,55)):
            other=self.normal.copy()
            other[y:y+h,x:x+w]=0
            self.assertIsNone(view.camera(self.before,other))

    def test_conflict_or_outside_tolerance(self):
        import numpy as np
        for scores in ((.99,.93),(.59,.82),(.90,.08),(.62,.95),(.94,.62)):
            with patch.object(view,"_score",side_effect=scores):
                self.assertIsNone(view.camera(self.before,self.normal))
        # Synthetic displacement is a rejection test, not another capture.
        for shift in (-20,20):
            self.assertIsNone(view.camera(self.before,np.roll(self.normal,shift,axis=0)))

    def test_non_m01_drag_details_and_transition(self):
        for n in ("joint034-game5","training034-f43",".runtime/live-steps/1797743660051.png",
                  ".runtime/live-steps/1797743662613.png",".runtime/court-mumu-01/1797766966800.png"):
            self.assertIsNone(view.camera(self.before,load(n)),n)


def replay():
    if Path(sys.executable).resolve().parent != KIT/"runtime":
        raise SystemExit("Use the selected ArkHarness portable Python with --frames")
    expected = {"joint034-clear":"drag", "joint034-r9late":"drag",
                "joint034-err7":"shopExpanded", "training034-drag":"shopExpanded",
                "training034-f43":None, "joint034-game5":None,
                ".runtime/live-steps/1797743660051.png":None, ".runtime/live-steps/1797743662613.png":None,
                ".runtime/court-mumu-01/1797766966800.png":None}
    held={name: load(name) for name in expected}
    rows=[]
    for n in (40,41,42):
        before=load(f"training034-f{n}")
        ref=view._reference(before)
        assert ref is not None
        for name,image in held.items():
            actual=view.camera(before,image)
            assert actual==expected[name],(name,actual)
            score={key:round(view._score(ref,image,key),4) for key in view._BOXES}
            rows.append(dict(reference=n,control=name,view=actual,scores=score))
    # A second scale algorithm bounds rounding effects only.
    for method in ("NEAREST","LANCZOS"):
        src=load("training034-f42",method)
        for name in ("joint034-clear","joint034-r9late","training034-drag"):
            assert view.camera(src,load(name,method)) == expected[name]
    samples=[]
    for _ in range(16):
        for control in held.values():
            t=perf_counter()
            view.camera(before,control)
            samples.append((perf_counter()-t)*1000)
    doc=dict(offline=True,deviceInputs=0,pairedTrainingDragCaptures=0,distinctReferences=3,
             distinctControls=len(expected),normalGeometryIsDragProxy=True,
             purpose="camera geometry only; normal-view controls are NOT active training drags",
             samples=len(samples),medianMs=round(median(samples),3),
             p95Ms=round(sorted(samples)[int(len(samples)*.95)],3),comparisons=rows)
    folder=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment047"))/"lesson-trace"
    folder.mkdir(parents=True,exist_ok=True)
    report=folder/("view.json" if ROOT==APP else "bundle-view.json")
    report.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(report,len(rows),"camera combinations",doc["medianMs"],doc["p95Ms"])


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        replay()
    else:
        unittest.main()
