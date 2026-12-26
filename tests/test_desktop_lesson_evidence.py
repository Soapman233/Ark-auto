"""Local deployment diagnostics. No inputs or physical target."""
import json
import os
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path[:0]=[str(APP/"tools"),str(ROOT/"tests")]
from test_desktop_course import request
from desktop_course import validate
from desktop_lesson_evidence import open_session
import desktop_lesson_move as move


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path=Path(directory.name).resolve()
        self.folder=self.path/"lesson-evidence"
        self.req=dict(request("deploy"),session=self.path.name,firstDeployment=True,lessonEvidence=True)
        self.report=NS(doc={},directory=self.path)
        self.guard=NS(token=self.req["token"],pc=False,event=Event(),markers=[self.path/"STOP"])
        self.image=np.zeros((720,1280,3),dtype=np.uint8)
        self.image[100,300]=[4,77,250]

    def begin(self,**kwargs):
        return open_session({**self.req,**kwargs},self.report,self.guard)

    def test_off_by_default_and_scoped_to_this_task(self):
        for setting in (False,1,"true",None):
            self.assertIsNone(self.begin(lessonEvidence=setting))
        for setting in (1,None,"true"):
            with self.assertRaises(ValueError):
                validate(dict(self.req,lessonEvidence=setting))
        self.assertNotIn("lessonEvidence",self.report.doc)
        for bad in (dict(session="other"),dict(token="other"),dict(device="pc"),dict(mode="joint"),
                    dict(confirmed=False),dict(firstDeployment=False),dict(replay=True)):
            self.assertIsNone(self.begin(**bad))
        self.guard.pc=True
        self.assertIsNone(self.begin())
        self.guard.pc=False
        self.guard.markers=[]
        self.assertIsNone(self.begin())
        self.assertFalse(self.folder.exists())

    def test_no_held_write_and_lossless_local_frames(self):
        rec=self.begin()
        rec.remember("unverified",self.image)
        rec.remember("lift",self.image[:-1])
        original=self.image.copy()
        rec.remember("lift",self.image)
        rec.remember("lift",self.image)
        self.image[:10]=215
        rec.remember("direction",self.image)
        self.assertFalse(self.folder.exists())
        rec.finish()
        rec.finish()
        self.assertEqual(self.report.doc["lessonEvidence"]["saved"],2)
        data=[json.loads(line) for line in (self.folder/"manifest.jsonl").read_text().splitlines()]
        self.assertEqual([r["stage"] for r in data],["lift","direction"])
        for frame,entry in zip((original,self.image),data,strict=True):
            with Image.open(self.folder/entry["image"]) as png:
                np.testing.assert_array_equal(np.asarray(png)[:,:,::-1],frame)
            self.assertEqual(entry["bgrSha256"],sha256(frame.tobytes()).hexdigest())
        self.assertEqual(rec.frames,[])

    def test_limit_and_stop_during_observation(self):
        rec=self.begin()
        for stage in ("before","lift","direction","after"):
            for _ in range(5):
                rec.remember(stage,self.image)
        self.assertEqual(len(rec.frames),9)
        (self.path/"STOP").touch()
        rec.finish()
        self.assertEqual(self.report.doc["lessonEvidence"]["state"],"stopped")
        self.assertIsNone(self.begin())
        self.assertFalse(self.folder.exists())

    def test_never_append_to_a_previous_capture(self):
        rec=self.begin()
        rec.remember("before",self.image)
        self.folder.mkdir()
        rec.finish()
        self.assertEqual(self.report.doc["lessonEvidence"]["state"],"error")
        self.assertEqual(list(self.folder.iterdir()),[])

    def test_failed_observation_never_replaces_a_checked_pair(self):
        rec=self.begin()
        for stage in ("before","lift","direction","after"):
            rec.remember(stage,self.image,diagnostic=True)
            rec.remember(stage,self.image,diagnostic=True)
        self.assertEqual(len(rec.frames),4)
        for stage in ("before","lift","direction","after"):
            for n in range(3):
                self.image[0,0,0]+=1
                rec.remember(stage,self.image)
                self.assertLessEqual(len(rec.frames),9)
        rec.finish()
        entries=[json.loads(row) for row in (self.folder/"manifest.jsonl").read_text().splitlines()]
        self.assertEqual(len(entries),9)
        self.assertFalse(any(r["diagnosticOnly"] or "unverified" in r["stage"] for r in entries))

    @staticmethod
    def hud(roi,single):
        values={140:"入门协议",128:"入门协议",443:"回合1",791:"25",591:"休息一下"}
        return [NS(text=values[roi[0]],score=.99)] if roi[0] in values else []

    def reader(self):
        reader=move.Reader.__new__(move.Reader)
        reader.evidence=self.begin()
        reader.tasker=None
        return reader

    def test_rejections_require_same_frame_training_and_round(self):
        reader=self.reader()
        for kind,rnd in [("joint",1),("trainingMenu",1),("exitPrompt",1),("interrupted",1),
                         ("trainingGuide",1),("trainingHud",2),("trainingHud",True),("trainingHud",None)]:
            reader.rejected("after",self.image,self.hud,NS(kind=kind,rnd=rnd))
        for missing in (128,140,443,791,591):
            def partial(roi,single):
                return [] if roi[0]==missing else self.hud(roi,single)
            reader.rejected("after",self.image,partial,NS(kind="trainingHud",rnd=1))
        self.assertEqual(reader.evidence.frames,[])
        self.guard.event.set()
        with patch.object(move,"frame_ocr") as ocr:
            reader.rejected("lift",self.image)
            ocr.assert_not_called()
        reader.evidence.finish()
        self.assertFalse(self.folder.exists())

    def test_unrecognized_panel_and_deployment_do_not_create_receipts(self):
        reader=self.reader()
        def carried(roi,single):
            text={12:"拜松",110:"55"}.get(roi[0])
            return [NS(text=text,score=.99)] if text else self.hud(roi,single)
        obs=NS(kind="trainingHud",rnd=1,guide=None)
        with patch.object(move,"frame_ocr",side_effect=[carried,self.hud]), \
                patch.object(move,"observe",return_value=obs), \
                patch.object(move.lesson,"milestone",return_value=None):
            self.assertIsNone(reader.inspect(self.image))
            self.image[0,0,0]+=1
            self.assertIsNone(reader.inspect(self.image))
        self.assertFalse(self.folder.exists())
        reader.evidence.finish()
        rows=[json.loads(row) for row in (self.folder/"manifest.jsonl").read_text().splitlines()]
        self.assertEqual([r["stage"] for r in rows],["direction_unverified","after_unverified"])
        self.assertTrue(all(r["diagnosticOnly"] for r in rows))
        self.assertEqual(set(self.report.doc),{"lessonEvidence"})


if __name__=="__main__":
    unittest.main()
