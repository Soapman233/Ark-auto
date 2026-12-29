"""Isolated local vision pipeline. No game data or bundled engine required."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
if cv2 is not None:
    import ark_supply_video as video
    import ark_supply_vision as vision


@unittest.skipUnless(cv2 is not None, "OpenCV and numpy required")
class OfflineVideo(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.start_patch(patch.object(video, "BASE", self.work/"library"))

    def start_patch(self, scope):
        scope.start()
        self.addCleanup(scope.stop)

    @staticmethod
    def screen(phase, level=0):
        img = np.full((720, 1280, 3), 40+level, np.uint8)
        if phase in ("self","peer","selected","confirm"):
            img[20:85, 166:349] = (193, 245, 10)
            for x,y in vision.cells():
                cv2.rectangle(img,(x,y),(x+287,y+241),(240,240,240),5)
        if phase == "peer":
            img[44:71,975:1082] = 250
        if phase == "selected":
            img[507:687,400:880] = (153,250,4)
        if phase == "confirm":
            img[246:478,368:912] = (230,230,230)
        if phase == "rack":
            img[643:715,900:1266] = 245
        return img

    def make(self, name, *, creator=None, match=None, sha=None, level=0, mode="standard",
             labels=("peer","other"), kind="video"):
        meta = dict(creator=creator or name, match=match or name, mode=mode,
                    sourceSha=sha or hashlib.sha256(name.encode()).hexdigest(), kind=kind)
        with video.create("sets", name) as folder:
            video.collect(folder, ((i, i*1000, self.screen(key,level)) for i,key in enumerate(labels)),
                          meta, dense=True)
        folder, info, digest, _ = video.dataset(name)
        video.write_labels(folder, digest, {r["file"]: key for r,key in zip(info["entries"],labels) if key})
        return folder

    def test_movie_to_fit_and_prediction_preserves_unreviewed_frames(self):
        path=self.work/"录像.avi"
        writer=cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 5, (640,360))
        self.assertTrue(writer.isOpened())
        try:
            for phase in ("other","peer","self","confirm","rack"):
                writer.write(cv2.resize(self.screen(phase),(640,360)))
        finally:
            writer.release()
        result=video.scan("pilot",path,creator="abc",match="game1",mode="standard",fps=5,dense=True)
        self.assertEqual(result["sourceSha"],hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(result["saved"],5)
        folder,info,digest,labels=video.dataset("pilot")
        self.assertEqual(labels,{})
        self.assertNotIn(str(self.work),str(info))
        self.assertEqual([r["ms"] for r in info["entries"]],[0,200,400,600,800])
        self.assertGreater(result["panelHints"],0)
        with self.assertRaises(ValueError):
            video.train("model",["pilot"])
        labels = {r["file"]:key for r,key in zip(info["entries"],("other","peer","self","unknown"))}
        video.write_labels(folder,digest,labels)
        report=video.train("model",["pilot"])
        self.assertEqual(report["counts"],dict(other=1,peer=1,self=1))
        self.assertEqual(report["heldOutFrames"],0)
        metrics=json.loads((video.BASE/"models/model/report.json").read_bytes())
        self.assertIsNone(metrics["heldOut"])
        scores=video.inspect("pilot","model")
        self.assertFalse(scores["canClick"] or scores["receiptVerified"])
        self.assertEqual(len(scores["rows"]),5)
        self.assertEqual(video.dataset("pilot")[3],labels)
        self.assertEqual([r["suggestion"] for r in scores["rows"][:3]],["other","peer","self"])

    def test_scan_retains_before_after_and_periodic_negatives(self):
        with video.create("sets","context") as folder:
            summary=video.collect(folder, ((t,t*1000,self.screen("peer" if t==6 else "other"))
                                           for t in range(50)), {})
            rows=json.loads((folder/"frames.json").read_bytes())["entries"]
        self.assertEqual([r["index"] for r in rows], [0,*range(4,17),46])
        self.assertEqual(summary["panelHints"],1)
        self.assertEqual(len(rows),len({r["file"] for r in rows}))

    def test_invalid_recording_never_publishes_partial_set(self):
        for path in ("https://example.com/record.mp4", "//host/record.avi", str(self.work/"none.avi")):
            with self.assertRaises((ValueError,OSError)):
                video.scan("bad",path,creator="abc",match="m",mode="standard")
        with self.assertRaises(ValueError), video.create("sets","bad") as folder:
            video.collect(folder, ((i,100,self.screen("peer")) for i in range(2)), {})
        self.assertFalse((video.BASE/"sets/bad").exists())

    def test_separate_authors_games_files_and_similar_frames(self):
        self.make("train")
        digest=hashlib.sha256(b"train").hexdigest()
        for i,options in enumerate((dict(creator="train"), dict(match="train"),
                                    dict(sha=digest), dict(level=1), dict(mode="ultimate"),
                                    dict(kind="archive"), dict(kind="synthetic"))):
            name=f"run{i}"
            self.make(name,**dict({"level":18},**options))
            with self.subTest(case=i), self.assertRaises(ValueError):
                video.train("new",["train"],[name])
            self.assertFalse((video.BASE/"models/new").exists())

    def test_holdout_records_per_class_and_unknown(self):
        phases=vision.CLASSES
        self.make("left",labels=phases)
        self.make("right",labels=phases,level=12)
        out=video.train("two",["left"],["right"])
        self.assertEqual(out["missing"],[])
        report=json.loads((video.BASE/"models/two/report.json").read_bytes())
        held=report["heldOut"]
        self.assertEqual((held["frames"],held["matches"],held["creators"]),(6,1,1))
        self.assertEqual(held["peerAsActive"],0)
        self.assertEqual(held["byClass"]["self"]["correct"],1)
        self.assertEqual(sum(sum(r.values()) for r in held["confusion"].values()),6)
        self.assertFalse(report["verifiedLive"] or report["canClick"] or report["receiptVerified"])
        model=json.loads((video.BASE/"models/two/model.json").read_bytes())
        model["coef"]=np.zeros_like(model["coef"]).tolist()
        model["bias"]=[0]*len(phases)
        self.assertEqual(vision.predict(model,vision.describe(self.screen("peer")))[0],"unknown")

    def test_missing_panel_overrides_a_high_turn_score(self):
        self.make("mixed")
        fitted=vision.fit(video.samples(["mixed"])[0])
        guess=vision.describe(self.screen("peer"))
        self.assertEqual(vision.predict(fitted,guess,panel=True)[0],"peer")
        self.assertEqual(vision.predict(fitted,guess,panel=False)[0],"unknown")
        title=self.screen("other")
        title[20:85,166:349]=(193,245,10)
        self.assertTrue(vision.panel_hint(title))
        self.assertFalse(all(vision.panel_cues(title)))

    def test_no_contradictory_frame_labels_or_duplicate_data(self):
        self.make("a",labels=("other","other","peer","peer"))
        rows,refs=video.samples(["a"])
        self.assertEqual(len(rows),2)
        self.assertEqual(refs[0]["unique"],2)
        folder,_,digest,labels=video.dataset("a")
        labels["frame-00000000.jpg"]="peer"
        video.write_labels(folder,digest,labels)
        with self.assertRaises(ValueError):
            video.samples(["a"])

    def test_manifest_labels_model_and_frame_integrity(self):
        folder=self.make("s1")
        with self.assertRaises(ValueError):
            self.make("s1")
        video.train("model",["s1"])
        (video.BASE/"models/model/model.json").write_text("{}")
        with self.assertRaises(ValueError):
            video.inspect("s1","model")
        (folder/"frame-00000000.jpg").write_bytes(b"different")
        with self.assertRaises(ValueError):
            video.samples(["s1"])
        (folder/"frames.json").write_text("{}")
        with self.assertRaises(ValueError):
            video.dataset("s1")
        for unsafe in ("..","../s1","http://test","CON","a/b","c:folder"):
            with self.assertRaises(ValueError):
                video.folder_for("sets",unsafe)

    def test_annotation_rechecks_changed_jpg_and_concurrent_labels(self):
        self.make("review",kind="synthetic")
        folder,info,digest,initial=video.dataset("review")
        a,b=[row["file"] for row in info["entries"]]
        def label(path,entries,labels,save,**kwargs):
            changed=dict(labels)
            changed[a]="self"
            original=(folder/a).read_bytes()
            (folder/a).write_bytes((folder/b).read_bytes())
            with self.assertRaises(ValueError):
                save(changed)
            (folder/a).write_bytes(original)
            with self.assertRaises(ValueError):
                save(dict(changed,**{"frame-00000999.jpg":"confirm"}))
            self.assertEqual(video.dataset("review")[3],initial)
            save(changed)
            self.assertEqual(video.dataset("review")[3],changed)
            save({})
            self.assertEqual(video.dataset("review")[3],{})
            video.write_labels(folder,digest,{b:"selected"})
            with self.assertRaises(ValueError):
                save(changed)
        with patch.dict(sys.modules,{"ark_video_label":SimpleNamespace(review=label)}):
            video.review("review")
        self.assertEqual(video.dataset("review")[3],{b:"selected"})


if __name__ == "__main__":
    unittest.main()
