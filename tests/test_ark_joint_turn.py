"""Synthetic local tests for turn hints. No recordings or device required."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
if cv2 is not None:
    import ark_joint_turn as turn


@unittest.skipUnless(cv2 is not None, "OpenCV and numpy required")
class JointTurn(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.labels = self.work/"labels.jsonl"
        self.manifest = self.work/"manifest.json"
        self.out = self.work/"out"
        self.meta = dict(clips=[], reviewedNoPrompt=[])
        self.rows = []
        for i, author in enumerate(("alpha", "bravo", "BRAVO", "charlie")):
            name = f"clip{i}"
            folder = self.work/name
            folder.mkdir()
            source = sha256(name.encode()).hexdigest()
            self.meta["clips"].append(dict(cid=name, creator=author, match=f"game{i}", sourceSha=source))
            (folder/"done.json").write_bytes(turn.encoded(dict(sourceSha=source)))
            for j, label in enumerate(("self", "peer", "other", "unknown")):
                frame = np.zeros((720, 1280, 3), np.uint8)
                x, y = turn.BOX[:2]
                if label == "self":
                    frame[y:y+9, x+10:x+36] = (235, 230, 220 if i == 0 else 50)
                    frame[y+4:y+6, x+10:x+34] = 0
                    frame[y+5, x+15] = 226
                    frame[y+4, x+16] = 226
                if label == "peer":
                    frame[y+5:y+17, x+30:x+42] = 210
                    frame[y+7:y+15, x+31:x+35] = 0
                frame[0, 0] = 1+4*i+j
                raw = cv2.imencode(".png", frame)[1].tobytes()
                filename = f"image-{j}.png"
                (folder/filename).write_bytes(raw)
                self.rows.append(dict(cid=name, file=filename, turn=label, sha256=sha256(raw).hexdigest()))

    def write_inputs(self):
        raw = b"".join(map(turn.encoded, self.rows))
        self.labels.write_bytes(raw)
        self.meta["labelsSha256"] = sha256(raw).hexdigest()
        self.manifest.write_bytes(turn.encoded(self.meta))

    def fit(self):
        return turn.fit(self.work, self.labels, self.manifest, self.out)

    def reject(self, pattern):
        self.write_inputs()
        with self.assertRaisesRegex(ValueError, pattern):
            self.fit()
        self.assertFalse(self.out.exists())

    def test_group_isolation_read_only_predictions_and_anonymous_outputs(self):
        self.write_inputs()
        report = self.fit()
        self.assertEqual(report["skippedUnknown"], 4)
        rows = list(map(json.loads, (self.out/"oof.jsonl").read_bytes().splitlines()))
        self.assertEqual(len(rows), 12)
        self.assertEqual(report["summary"]["all"]["candidate"]["correct"], 12)
        self.assertEqual(report["summary"]["g02"]["candidate"]["n"], 6)
        groups = {"g01", "g02", "g03"}
        for r in rows:
            source = self.rows[r["line"]-1]
            model = json.loads((self.out/("without-"+r["group"]+".json")).read_bytes())
            self.assertEqual(set(model["train"]), groups-{r["group"]})
            img = turn.read_image(self.work/source["cid"]/source["file"])
            result = turn.predict(model, img)
            for data in (result, model, report, r):
                self.assertTrue(data["offline"])
                self.assertFalse(data["canClick"] or data["verifiedLive"] or data["supplyVerified"])
            self.assertEqual(result["candidate"], r["target"])
            self.assertEqual(result["similarity"], r["similarity"])
        for name, expected in report["hashes"].items():
            raw = (self.out/name).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), expected)
            for forbidden in (b"alpha", b"bravo", b"clip0", b"game0", b"image-", str(self.work).encode()):
                self.assertNotIn(forbidden, raw)
        with self.assertRaisesRegex(ValueError, "新"):
            self.fit()

    def test_only_explicitly_reviewed_unknown_is_counted_as_no_prompt(self):
        self.meta["reviewedNoPrompt"] = [self.rows[3]["sha256"]]
        self.write_inputs()
        report = self.fit()
        self.assertEqual(report["skippedUnknown"], 3)
        self.assertEqual(report["summary"]["noPrompt"]["candidate"]["n"], 5)
        self.assertEqual(report["summary"]["explicit"]["candidate"]["n"], 8)

    def test_cannot_relabel_known_turn_via_review_list(self):
        self.meta["reviewedNoPrompt"] = [self.rows[0]["sha256"]]
        self.reject("复核")

    def test_same_game_across_creators(self):
        self.meta["clips"][1]["match"] = "GAME0"
        self.reject("同一局")

    def test_reused_source_digest(self):
        self.meta["clips"][1]["sourceSha"] = self.meta["clips"][0]["sourceSha"]
        self.reject("重复录像")

    def test_duplicate_frame_across_creators(self):
        self.rows[4]["sha256"] = self.rows[0]["sha256"]
        self.reject("重复帧")

    def test_changed_sampling_record(self):
        self.meta["clips"][0]["sourceSha"] = "0"*64
        self.reject("采样清单")

    def test_changed_frame(self):
        (self.work/"clip0/image-0.png").write_bytes(b"changed")
        self.reject("图片 SHA")

    def test_changed_labels(self):
        self.write_inputs()
        self.labels.write_bytes(self.labels.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError, "标签 SHA"):
            self.fit()

    def test_forbid_paths_and_invalid_class(self):
        row = self.rows[0]
        row["file"] = "../image-0.png"
        self.reject("帧文件名")
        row.update(file="image-0.png", turn="act")
        self.reject("轮次标注")

    def test_missing_training_class(self):
        self.rows[0]["turn"] = "unknown"
        self.reject("本人和队友")

    def test_bad_model_or_bad_image_is_not_a_hint(self):
        self.write_inputs()
        self.fit()
        img = turn.read_image(self.work/"clip0/image-0.png")
        model = json.loads((self.out/"model.json").read_bytes())
        for field, value in (("canClick", True), ("verifiedLive", True), ("offline", False),
                             ("threshold", 0), ("box", []), ("supplyVerified", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                turn.predict({**model, field: value}, img)
        with self.assertRaises(ValueError):
            turn.predict(model, img[:-1])
        model["templates"]["peer"][0][0] = float("nan")
        with self.assertRaises(ValueError):
            turn.predict(model, img)

    def test_ambiguous_bright_block_abstains(self):
        self.write_inputs()
        self.fit()
        model = json.loads((self.out/"model.json").read_bytes())
        bright = np.full((21, 94, 3), 240, np.uint8)
        hint = turn.predict(model, bright)
        self.assertEqual(hint["candidate"], "abstain")
        self.assertFalse(hint["canClick"])


if __name__ == "__main__":
    unittest.main()
