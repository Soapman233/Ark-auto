"""Offline slot hints. Neither unit tests nor --frames can dispatch a gesture."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment052"))/"review"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import numpy as np
import desktop_bench_review as review


def row(slot, score):
    return dict(occupied=True, p_empty=.01, slot=slot, operator="黑键", tier=4, gold=False,
                confidence=score, top=[("黑键", score), ("甲", .05), ("乙", .03)])


class ReviewTests(unittest.TestCase):
    def test_duplicate_recovery_is_limited_to_the_verified_source(self):
        req=dict(mode="joint", device="adb", token="127.0.0.1:16384", modeId="mode_multi_abyss")
        proof=dict(id=review.FROSTLEAF, stage="act3autochess_m12", modeId=req["modeId"], round=1,
                   guarded=False, gesture=False, noInput=dict(reason="source_duplicate"))
        self.assertTrue(review.duplicate_recovery_source(req,proof))
        for field,value in (("device","pc"),("token",""),("token","127.0.0.1:16416"),("mode","solo"),
                            ("modeId","mode_multi_funny"),("stageId","act3autochess_m01")):
            self.assertFalse(review.duplicate_recovery_source({**req,field:value}, proof))
        for field,value in (("id",review.OPERATOR),("round",True),("round",2),("stage","another"),
                            ("modeId","mode_multi_funny"),("guarded",True),("gesture",True),
                            ("noInput",{}),("noInput",dict(reason="native_budget"))):
            self.assertFalse(review.duplicate_recovery_source(req, {**proof,field:value}))

    def setUp(self):
        class FieldRecognizer:
            __module__ = "field_infer"
            hand = [[100+i*100, 609] for i in range(10)]

            def recognize_bench(model, image, **kwargs):
                self.assertIsNot(model, self.model)
                self.assertEqual(model.hand, [[900,609],[900,605]])
                self.assertEqual(kwargs, dict(view="normal", include_empty=True))
                self.assertEqual(image[603,900].tolist(),[3,2,1])
                return self.rows

        self.model = FieldRecognizer()
        self.rows = [row(0,.63), row(1,.81)]
        self.centers = deepcopy(self.model.hand)
        self.reader = NS(slots={"hand":{"centersByView":{"normal":self.centers}}})
        self.image = np.zeros((720,1280,3),dtype=np.uint8)
        self.image[603,900] = [1,2,3]
        self.image.flags.writeable = False
        self.field = NS(np=np, recognizer=Mock(return_value=self.model), FIELD_CONFIDENCE=.8,
                        confident_operator=lambda r:r["confidence"]>=.8,
                        field_identity=Mock(return_value=dict(id=review.OPERATOR,candidateIds=[review.OPERATOR])))
        hand = NS(recognizer=self.field.recognizer)
        self.enterContext(patch.dict(sys.modules,{"harness.screen":NS(hand=hand),
                                                 "harness.screen.board":NS(field=self.field)}))

    def read(self, image=None):
        return review.hint(self.reader, self.image if image is None else image, 8, review.OPERATOR)

    def test_read_only_copy_and_subject_pixels(self):
        first = self.read()
        self.assertEqual(self.model.hand,self.centers)
        self.assertEqual(first["screenSlot"],8)
        self.assertEqual(first["shiftedConfidence"],.81)
        self.assertNotIn("status",first)
        self.assertEqual(first["frameHash"],sha256(self.image).hexdigest())
        self.assertFalse(review.fresh_native(first,self.reader,self.image))
        next_image=self.image.copy()
        next_image[10,10]=255
        self.assertFalse(review.fresh_native(first,self.reader,next_image))
        next_image[601,900]=255
        self.assertTrue(review.fresh_native(first,self.reader,next_image))
        self.assertFalse(review.agree(first,None))
        self.assertFalse(review.agree(None,first))
        self.assertFalse(review.agree(first,self.read(self.image.copy())))
        changed = self.image.copy()
        changed[46,1120] = 50
        self.assertFalse(review.agree(first,self.read(changed)))
        changed[556:576,895:910] = 150
        self.assertTrue(review.agree(first,self.read(changed)))

    def test_conflicts_and_low_occupancy_at_either_center(self):
        for idx in range(2):
            for bad in (dict(slot=not idx), dict(slot=1-idx), dict(occupied=False), dict(occupied=1),
                        dict(p_empty=.06), dict(p_empty=float("nan")), dict(p_empty=-1),
                        dict(operator="甲"), dict(operator=None), dict(gold=0), dict(gold=True),
                        dict(tier=4.),dict(tier=3),dict(confidence=float("nan")),dict(top=[]),
                        dict(top=[("甲",.63),("黑键",.05),("乙",.03)]),
                        dict(top=[("黑键",self.rows[idx]["confidence"]),("甲",.21),("乙",.03)])):
                with self.subTest(index=idx,bad=bad),patch.dict(self.rows[idx],bad):
                    self.assertIsNone(self.read())
        for vals in ((.81,.95),(.59,.91),(.71,.7999),(.73,.8),(.67,1.1)):
            self.rows = [row(i,v) for i,v in enumerate(vals)]
            self.assertIsNone(self.read())
        self.rows = [row(0,.61),row(1,.91)]
        self.field.confident_operator = lambda r:False
        self.assertIsNone(self.read())

    def test_alternate_identity_is_never_accepted(self):
        for mismatch in (None,dict(id="wrong",candidateIds=["wrong"]),
                         dict(id=review.OPERATOR,candidateIds=[review.OPERATOR,"second"])):
            self.field.field_identity.return_value = mismatch
            self.assertIsNone(self.read())
        self.field.field_identity.side_effect = [dict(id=review.OPERATOR,candidateIds=[review.OPERATOR]), None]
        self.assertIsNone(self.read())

    def test_unsupported_model_geometry_and_invalid_requests(self):
        for bad in (None, False, 8., -1, 10):
            self.assertIsNone(review.hint(self.reader,self.image,bad,review.OPERATOR))
        self.assertIsNone(review.hint(self.reader,self.image,8,"chess_char_4_01_b"))
        self.assertIsNone(self.read(self.image[1:]))
        self.assertIsNone(self.read(self.image.view(np.int8)))
        self.field.recognizer.assert_not_called()
        with patch.object(review,"copy",return_value=self.model):
            self.assertIsNone(self.read())
        self.assertEqual(self.model.hand,self.centers)
        self.centers[8] = [925,607]
        self.assertIsNone(self.read())
        self.field.recognizer.return_value = None
        self.assertIsNone(self.read())
        self.field.field_identity.assert_not_called()

    def test_audit_rejects_missing_forged_or_reused_fields(self):
        a = self.read()
        b = dict(a,frameHash="a"*64,slotHash="b"*64)
        self.assertTrue(review.agree(a,json.loads(json.dumps(b))))
        for key in b:
            bad = b.copy()
            bad.pop(key)
            self.assertFalse(review.agree(a,bad))
        for changes in (dict(screenSlot=7),dict(screenSlot=True),dict(screenSlot=8.0),
                        dict(id="bad"), dict(tier=4.),dict(gold=0),dict(gold=True),
                        dict(confidence=False),dict(confidence=.8),dict(confidence=.5999),
                        dict(shiftedConfidence=.8009),dict(shiftedConfidence=float("nan")),
                        dict(shiftedConfidence=2),dict(shiftedConfidence=True),
                        dict(frameHash=a["frameHash"]),dict(slotHash=a["slotHash"]),
                        dict(frameHash="a"*63),dict(slotHash="X"*64),dict(slotHash=[])):
            self.assertFalse(review.agree(a,dict(b,**changes)),changes)
            self.assertFalse(review.agree(dict(b,**changes),a),changes)


def frames():
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1")
    os.chdir(KIT)
    from harness.screen.read import CATALOG, Reader
    from harness.screen.device.hud import read_json
    from harness.screen.board import field
    from harness.screen.native import OfflineController
    from desktop_bench import source_slot
    from desktop_probe import decode_frame
    from ladder_performance import install_field_budget
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from PIL import Image

    class Passive(OfflineController):
        inputs = 0
        def refuse(self,*args):
            self.inputs += 1
            return False
        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_on_error(False)
    Tasker.set_save_draw(False)
    install_field_budget(2)
    reader = Reader(CATALOG,read_json(KIT/"calib/slots.json"))
    model = field.recognizer()
    original = deepcopy(model.hand)
    ctrl = Passive(np.zeros((1080,1920,3),dtype=np.uint8))
    assert ctrl.set_screenshot_target_long_side(1280) and ctrl.post_connection().wait().succeeded
    rows = {}
    # Evidence of slot recognition only. R9 is in battle and cannot authorize a drag.
    # The R10 frames have a 72-second gap, outside any consecutive confirmation window.
    for key in ("9go","r9late","clear","game5","r4b","bought","err7"):
        path = ROOT/".runtime/trial10"/f"joint034-{key}.png"
        with Image.open(path) as raw:
            ctrl.image = np.asarray(raw.convert("RGB"))[:,:,::-1].copy()
        shot = ctrl.post_screencap().wait()
        assert shot.succeeded
        image = shot.get()
        samples = {i:review.hint(reader,image,i,review.OPERATOR) for i in range(10)}
        matches = [i for i,hint in samples.items() if hint]
        assert matches == ([8] if key in ("9go","r9late","clear") else []), (key,matches)
        if matches:
            assert source_slot(reader,image,8) is None
            assert not review.agree(samples[8],review.hint(reader,image.copy(),8,review.OPERATOR))
        if key=="r4b":
            assert source_slot(reader,image,6)["name"]=="镜匠" and source_slot(reader,image,0)["status"]=="empty"
        rows[key] = dict(sha256=sha256(path.read_bytes()).hexdigest(),native=samples[8],
                         desktop=review.hint(reader,decode_frame(path),8,review.OPERATOR))
        if key=="clear":
            times=[]
            for _ in range(20):
                start=perf_counter_ns()
                again=review.hint(reader,image,8,review.OPERATOR)
                times.append((perf_counter_ns()-start)/1e6)
                assert again==samples[8]
        assert model.hand==original and model is field.recognizer()
    assert rows["r9late"]["desktop"] is None
    assert review.agree(rows["r9late"]["native"],rows["clear"]["native"]) and ctrl.inputs==0
    result=dict(offline=True,deviceInputs=ctrl.inputs,frames=rows,slotsChecked=10*len(rows),
                sameSlotAppearance=True,verifiedLive=False,consecutiveFrames=False,
                scope="Read-only slot evidence only. R10 frames are 72 seconds apart. R9 is in battle.",
                medianMs=round(median(times),3),p95Ms=round(sorted(times)[18],3),repeats=len(times))
    OUT.mkdir(parents=True,exist_ok=True)
    dest = OUT/("source.json" if APP==ROOT else "bundle.json")
    dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(dest,result["medianMs"],result["p95Ms"])


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv.pop()
        if Path(sys.executable).resolve().parent != KIT/"runtime":
            raise SystemExit("Run with the selected package's Python")
        frames()
    else:
        unittest.main()
