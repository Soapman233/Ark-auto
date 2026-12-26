"""Frostleaf source review. --frames replays the R1 stop, never sends input."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment053")).resolve() / "live-audit"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_bench_review as review
import desktop_move_audit as audit
import desktop_move_guard as guard

MODE = "mode_multi_abyss"
ID = review.FROSTLEAF
REQUEST = dict(round=1, modeId=MODE, sourceIndex=8, uid=2, id=ID, stage="act3autochess_m12",
               row=9, col=4, dir="RIGHT", count=1, cap=8, guarded=False, gesture=False)
RUN = "20261224-213537-7cc238"
SCREEN = "maa/on_error/2026.12.24-21.35.58.574_Board.Begin.png"
DIGEST = "dd28b59108d397e014db966f121cd7f8a6924fd0067b9a530274e93c631399eb"


class FrostleafTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.rows = [dict(occupied=True, p_empty=.0003, slot=i, operator="霜叶", tier=1, gold=False,
                          confidence=s, top=[("霜叶", s), ("可露希尔", .0541), ("折桠", .0312)])
                     for i,s in enumerate((.5475, .8174, .9052))]

        class FieldRecognizer:
            __module__ = "field_infer"
            hand = [[100 + i*100, 609] for i in range(10)]

            def recognize_bench(model, image, **kwargs):
                self.assertIsNot(model, self.model)
                self.assertEqual(model.hand, [[900,609],[900,605],[900,601]])
                self.assertEqual(kwargs, dict(view="normal", include_empty=True))
                return self.rows

        self.model = FieldRecognizer()
        self.reader = NS(slots={"hand":{"centersByView":{"normal":deepcopy(self.model.hand)}}})
        self.image = np.zeros((720,1280,3),dtype=np.uint8)
        field = NS(np=np, recognizer=Mock(return_value=self.model), FIELD_CONFIDENCE=.8,
                   confident_operator=lambda r:r["confidence"]>=.8,
                   field_identity=Mock(return_value=dict(id=ID,candidateIds=[ID])))
        self.enterContext(patch.dict(sys.modules, {"harness.screen":NS(hand=NS(recognizer=field.recognizer)),
                                                  "harness.screen.board":NS(field=field)}))
        self.field = field
        self.p = REQUEST.copy()
        self.live = NS(state=NS(game=0,holdings_round=1),guard=NS(check=Mock()),
                       prep_deadline=lambda:120.,row=dict(reserveSec=16.5))
        self.pre = guard._Preflight(self.live,self.p)
        self.enterContext(patch.object(guard, "_request", return_value=REQUEST.copy()))

    def sample(self):
        h = review.hint(self.reader, self.image, 8, ID)
        return dict(round=1, count=1, modeId=MODE, seconds=20, tile="empty", hint=h)

    def observe(self, start, seconds=20):
        obs = dict(self.sample(), seconds=seconds)
        self.assertIsNotNone(obs["hint"])
        with patch.object(guard, "_read", return_value=obs),patch.object(guard, "perf_counter", return_value=start+.2):
            return self.pre.observe(None,start)

    def test_bound_to_identity_and_opening(self):
        self.assertTrue(self.pre.enabled)
        for changes in (dict(id=review.OPERATOR), dict(id=ID+"x"), dict(modeId="mode_multi_funny"),
                        dict(modeId="mode_multi_normal"), dict(round=2), dict(round=True)):
            self.assertFalse(guard._Preflight(self.live,dict(REQUEST,**changes)).enabled)
        for i in range(3):
            for bad in (dict(slot=9),dict(occupied=False),dict(p_empty=.06),dict(gold=True),dict(tier=2),
                        dict(operator="黑键"),dict(top=[("霜叶",self.rows[i]["confidence"]),("甲",.11),("乙",.02)])):
                with self.subTest(i=i,bad=bad),patch.dict(self.rows[i],bad):
                    self.assertIsNone(self.sample()["hint"])
        for i,score in ((0,.4999),(0,.8),(1,.8),(2,.8999),(2,float("nan"))):
            with patch.dict(self.rows[i],confidence=score,top=[("霜叶",score),("甲",.05),("乙",.03)]):
                self.assertIsNone(self.sample()["hint"])
        self.field.field_identity.return_value = dict(id=ID,candidateIds=[ID,"other"])
        self.assertIsNone(self.sample()["hint"])
        self.assertEqual(self.model.hand,self.reader.slots["hand"]["centersByView"]["normal"])

    def test_new_frames_and_audited_offsets(self):
        self.assertIsNone(self.observe(100.))
        self.assertFalse(self.p["guarded"])
        self.image[580,900] = 1
        self.assertTrue(self.observe(100.35,19))
        self.assertEqual(self.p["sourceCheck"],"reviewed")
        self.assertFalse(self.p["gesture"])
        def verify():
            audit._source_proof(self.p,MODE,ID,8,2,(9,4),1,19,60)
        verify()
        first,second = (self.p["sourceReview"][k]["hint"] for k in ("first","second"))
        self.assertEqual(first["shifted8Confidence"],.9052)
        for bad in (dict(shifted8Confidence=.8999), dict(shifted8Confidence=True),dict(shiftedConfidence=.8),
                    dict(slotHash=first["slotHash"]),dict(frameHash=first["frameHash"]),
                    dict(confidence=.4999),dict(confidence=.8),dict(tier=4),dict(screenSlot=0)):
            with patch.dict(second,bad),self.assertRaises(audit._MissingProof):
                verify()
        with patch.dict(second):
            second.pop("shifted8Confidence")
            with self.assertRaises(audit._MissingProof):
                verify()
        other = dict(id=review.OPERATOR,tier=4,confidence=.65)
        with patch.dict(second,other):
            self.assertFalse(review.agree(first,second))
            with patch.dict(first,other), self.assertRaises(audit._MissingProof):
                verify()

    def test_duplicate_short_budget_and_stop(self):
        with self.assertRaisesRegex(RuntimeError,"剩余时间"):
            self.observe(100.,17)
        self.assertIsNone(self.observe(100.))
        self.image[10,10] = 1
        with self.assertRaisesRegex(RuntimeError,"不一致"):
            self.observe(100.3)
        self.image[580,900] = 1
        self.live.guard.check.side_effect = RuntimeError("STOP")
        with self.assertRaisesRegex(RuntimeError,"STOP"):
            self.observe(100.5)
        self.assertFalse(self.p["guarded"] or self.p["gesture"])


def frames():
    """Use only the real saved frame. Repeating it must never authorize a move."""
    base = Path(os.environ.get("LOCALAPPDATA","."))/"ArkAuto/packs/E61BDD6BEFEE6C5F/runs/desktop"/RUN
    archive = Path(os.environ.get("ARK_FROSTLEAF_RUN",base)).resolve()/"live/alpha-ark"
    shot, decisions = archive/SCREEN, archive/"game00/decisions.jsonl"
    for path in (shot, decisions):
        if not path.is_file():
            raise SystemExit(f"缺少霜叶第 1 回合实机回放文件 {path}。请设置 ARK_FROSTLEAF_RUN 指向原始 {RUN} 目录。")
    if sha256(shot.read_bytes()).hexdigest() != DIGEST:
        raise SystemExit(f"实机截图 SHA-256 不匹配，已中止回放 {shot}")
    rows = [json.loads(line) for line in decisions.read_text(encoding="utf8").splitlines()]
    assert rows[-1]["decision"]=="stop" and rows[-1]["screenshot"]==SCREEN
    p = rows[-2]["moveProof"]
    assert rows[-2]["decision"]=="deployment unverified" and p==REQUEST
    assert rows[-3]["state"]["self"]["hand"][8]["id"]==ID
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",ARK_HARNESS_CONFIG=str(KIT/"config.yaml"))
    OUT.mkdir(exist_ok=True,parents=True)
    os.chdir(OUT)
    import numpy as np
    from PIL import Image
    from harness import live
    from harness.config import settings
    from harness.screen import capture, commander, deploy, native
    from harness.screen.board import field
    from harness.screen.session import run, task_recognition
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from ladder_performance import install_field_budget
    import desktop_bench as bench

    class Passive(native.OfflineController):
        inputs = 0
        def refuse(self,*args):
            self.inputs += 1
            return False
        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    with Image.open(shot) as raw:
        image = np.asarray(raw.convert("RGB"))[:,:,::-1].copy()
    assert image.shape==(720,1280,3)
    ctrl = Passive(image)
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    seen = []
    with (TemporaryDirectory(dir=OUT,ignore_cleanup_errors=True) as tmp,
          patch.object(capture,"connect",side_effect=AssertionError("No device")),
          patch.object(commander,"build_card_templates",return_value=None)):
        session = capture.session(controller=ctrl,catalog=settings("paths").catalog,log_dir=Path(tmp))
        reader = session.reader
        reader.mode_id_hint, reader.band_id_hint = MODE, "band_bonus"
        model = field.recognizer()
        original = deepcopy(model.hand)
        board = deploy.read_board(KIT/"calib/board.m12.json")
        app = NS(reader=reader, state=NS(round=1,mode_id=MODE), board_calibration=lambda stage:board,
                 gd=live.load(live.NEWSIM_CATALOG).for_mode(MODE),model_state=rows[-3]["state"])
        assert guard._Preflight(app,p).enabled
        assert bench.source_slot(reader,image,8) is None
        assert guard._tile(app,image,p)=="empty"
        assert [i for i in range(10) if review.hint(reader,image,i,ID)]==[8]
        assert not review.hint(reader,image,8,review.OPERATOR)
        def inspect(context,argv):
            frame = native.Frame(context,argv.image)
            assert np.array_equal(frame.image,image)
            assert guard._read(app,frame,p,True) is None
            obs = guard._read(app,frame,p,True,allow_hint=True)
            assert obs and obs["seconds"]==20 and obs["count"]==1 and obs["tile"]=="empty"
            assert obs["hint"]["id"]==ID and obs["hint"]["screenSlot"]==8
            assert not review.agree(obs["hint"],review.hint(reader,image.copy(),8,ID))
            assert not review.fresh_native(obs["hint"],reader,image)
            # An already resolved native slot must never be replaced by a hint.
            slot = dict(screenSlot=8,status="occupied",id=ID)
            with (patch.object(bench,"source_slot",return_value=slot),
                  patch.object(review,"hint",side_effect=AssertionError("native takes priority"))):
                assert guard._read(app,frame,p,True,allow_hint=True)["hint"] is None
                slot["id"] = review.OPERATOR
                assert guard._read(app,frame,p,True,allow_hint=True) is None
            seen.append(obs)
            return (0,0,1,1)
        probe = dict(recognition="Custom", custom_recognition="ArkDeploy", action="DoNothing",
                     pre_delay=0,post_delay=0,timeout=500)
        with task_recognition(session.tasker,"ArkDeploy",NS(analyze=inspect)):
            assert run(session.tasker,"Test.Probe",{"Test.Probe":probe}).succeeded
        assert len(seen)==1 and model.hand==original and ctrl.inputs==0
    result = dict(offline=True,deviceInputs=ctrl.inputs,verifiedLive=False,run=RUN,sha256=DIGEST,
                  nativeSource=None,observation=seen[0],anotherFrameRequired=True,duplicateRejected=True,
                  scriptedControls=["strong native ID", "conflicting native ID"],gesture=False)
    dest = OUT/("source.json" if APP==ROOT else "bundle.json")
    dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(dest,seen[0])


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        frames()
    else:
        unittest.main()
