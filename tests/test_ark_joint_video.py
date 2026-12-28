"""Synthetic frames only. No game, recordings or desktop runtime required."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
if cv2 is not None:
    import ark_joint_video as video


@unittest.skipUnless(cv2 is not None, "OpenCV and numpy required")
class JointVideo(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=os.getenv("ARK_EVIDENCE_OUTPUT"))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root/"candidate"

    def picture(self, label, group=0):
        frame = np.full((720,1280,3), 12+group*38, dtype=np.uint8)
        frame[:160] = 15
        if label in ("waiting", "readyButton"):
            frame[10:28,570:607] = 220
            frame[86:118,1110:1230] = (65,8,204) if label == "readyButton" else (195,195,195)
            frame[88:114,1130:1220:5] = 20
        if label == "battle":
            frame[18:41,610:651] = (6,130,225)
        return frame

    def fixtures(self):
        self.labels = []
        self.spec = dict(mode="ultimate", sources={})
        for n, creator in enumerate(("a","b","c","B")):
            cid = "s"+str(n)
            folder = self.root/cid
            folder.mkdir()
            index = []
            for i, label in enumerate(video.CLASSES):
                raw = cv2.imencode(".jpg", self.picture(label,n))[1].tobytes()
                (folder/f"{i:05}.jpg").write_bytes(raw)
                index.append(dict(index=i*30, seconds=i, ms=i*1000, sha256=sha256(raw).hexdigest()))
                self.labels.append(dict(cid=cid, second=i, label=label))
            blob = b"".join((json.dumps(row)+"\n").encode() for row in index)
            (folder/"index.jsonl").write_bytes(blob)
            info = dict(indexSha=sha256(blob).hexdigest(), sourceSha=sha256(cid.encode()).hexdigest())
            (folder/"done.json").write_bytes(video.encoded(dict(info, cid=cid, samples=4,lastMs=3000)))
            self.spec["sources"][cid] = dict(info, match=cid, creator=creator)

    def train(self, crossfit=True):
        config, labels = self.root/"config.json", self.root/"labels.json"
        config.write_bytes(video.encoded(self.spec))
        labels.write_bytes(video.encoded(self.labels))
        return video.train(self.root,config,labels,self.dest,crossfit=crossfit)

    def test_fit_by_author_and_score_without_refit_leakage(self):
        self.fixtures()
        report = self.train()
        self.assertEqual(report["heldOut"],16)
        self.assertEqual([f["heldOut"] for f in report["folds"]],[4,8,4])
        self.assertFalse(report["allDataRefitEvaluated"])
        self.assertEqual(report["correct"],16)
        self.assertEqual(report["falseReady"],0)
        for item in [report, *report["folds"]]:
            raw = (self.dest/item.get("file","model.json")).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(),item["modelSha"])
            model = json.loads(raw)
            self.assertFalse(model["canClick"])
            self.assertFalse(model["verifiedLive"])
            self.assertEqual(len(model["trainingSources"]),4-item["heldOut"]//4 if "file" in item else 4)
            for label in video.CLASSES:
                self.assertEqual(video.predict(model,video.describe(self.picture(label))),label)
        with self.assertRaises(ValueError):
            self.train()

    def test_reserved_author_never_used_for_refit(self):
        self.fixtures()
        self.spec["heldOutCreators"] = ["B"]
        with self.assertRaises(ValueError):
            self.train()
        report = self.train(crossfit=False)
        self.assertEqual(report["heldOut"],8)
        model = json.loads((self.dest/"model.json").read_bytes())
        self.assertNotIn(self.spec["sources"]["s3"]["sourceSha"],model["trainingSources"])
        model["canClick"] = True
        with self.assertRaises(ValueError):
            video.predict(model,video.describe(self.picture("waiting")))

    def test_no_crossing_games_or_copied_recordings(self):
        self.fixtures()
        self.spec["sources"]["s0"]["match"] = "S1"
        with self.assertRaisesRegex(ValueError, "match"):
            self.train()
        self.assertFalse(self.dest.exists())
        self.spec["sources"]["s0"]["sourceSha"] = self.spec["sources"]["s2"]["sourceSha"]
        with self.assertRaises(ValueError):
            self.train()

    def test_conflicting_labels_and_damaged_inputs(self):
        self.fixtures()
        self.labels.append(dict(self.labels[0],label="other"))
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.train()
        self.labels.pop()
        jpg = self.root/"s0"/"00000.jpg"
        jpg.write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            self.train()
        self.labels[0]["label"] = "unknown"
        rows = video.load_rows(self.root, self.spec, self.labels)
        self.assertEqual(len(rows),15)
        (self.root/"s0"/"index.jsonl").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.train()
        self.assertFalse(self.dest.exists())

    def test_controls_need_consistent_title_and_no_transition(self):
        self.fixtures()
        model = video.fit(video.load_rows(self.root,self.spec,self.labels),"ultimate")
        model["coef"] = np.zeros_like(model["coef"]).tolist()
        model["bias"] = [1,0,0,0]
        dark = self.picture("waiting")
        dark[82:118,1116:1160] = (170,170,150)
        self.assertEqual(video.predict(model,video.describe(dark)),video.UNKNOWN)
        banner = self.picture("readyButton")
        banner[320:352,628:841] = (6,80,205)
        self.assertEqual(video.predict(model,video.describe(banner)),video.UNKNOWN)
        self.assertEqual(video.predict(model,video.describe(self.picture("other"))),video.UNKNOWN)
        with self.assertRaises(ValueError):
            video.describe(banner[:60])

    def test_sample_real_avi_and_refuse_overwrite(self):
        avi = self.root/"short.avi"
        writer = cv2.VideoWriter(str(avi),cv2.CAP_FFMPEG,cv2.VideoWriter_fourcc(*"MJPG"),4,(1280,720))
        try:
            self.assertTrue(writer.isOpened())
            for label in ("battle","waiting"):
                for i in range(4):
                    writer.write(self.picture(label))
        finally:
            writer.release()
        info = video.sample(self.dest,avi,"demo")
        self.assertEqual(len(video._manifest(self.dest,"demo",info)),2)
        self.assertEqual(info["sourceSha"],sha256(avi.read_bytes()).hexdigest())
        with self.assertRaises(ValueError):
            video.sample(self.dest,avi,"demo")

    def test_failed_sample_never_visible(self):
        source = self.root/"incomplete.mp4"
        source.write_bytes(b"\x00\x00\x00\x18ftyp"+b"x"*100)
        with patch.object(video,"iter_frames",return_value=(i for i in ())):
            with self.assertRaises(ValueError):
                video.sample(self.dest, source, "missing")
        self.assertFalse((self.dest/"missing").exists())


if __name__ == "__main__":
    unittest.main()
