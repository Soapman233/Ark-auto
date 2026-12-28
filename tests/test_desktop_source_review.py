"""Two weak hand observations are not two gestures. OfflineController only."""
from copy import deepcopy
import json, os, sys
from pathlib import Path
from types import SimpleNamespace as NS
from time import perf_counter
from unittest.mock import Mock,patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path[:0]=[str(APP/"tools"),str(ROOT/"tests"),str(KIT)]
import desktop_move_guard as guard
import desktop_move_audit as audit
from desktop_bench_review import OPERATOR

MODE="mode_multi_funny"
def hint(char):
    return dict(screenSlot=8,id=OPERATOR,gold=False,tier=4,confidence=.72,shiftedConfidence=.86,
                frameHash=char*64,slotHash=(char+"1")*32)

def sample(seconds=44,char="a"):
    return dict(round=10,count=7,modeId=MODE,seconds=seconds,tile="empty",hint=hint(char))


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.now=100.
        self.deadline=144.
        self.p=dict(round=10,count=7,cap=8,modeId=MODE,id=OPERATOR,sourceIndex=8,uid=17,
                    row=9,col=9,stage="act3autochess_m01",dir="RIGHT",gesture=False,guarded=False)
        self.live=NS(state=NS(game=1,holdings_round=10),guard=NS(check=Mock()),
                     prep_deadline=lambda:self.deadline,row=dict(reserveSec=16.5))
        self.current=deepcopy(self.p)
        for name,fn in (("perf_counter",lambda:self.now),("_request",lambda *a,**kw:self.current)):
            m=patch.object(guard,name,fn)
            m.start()
            self.addCleanup(m.stop)
        self.check=guard._Preflight(self.live,self.p)

    def read(self,obs,start):
        with patch.object(guard,"_read",return_value=obs):
            return self.check.observe(None,start)

    def first(self):
        self.now=100.3
        self.assertIsNone(self.read(sample(),100.))
        self.assertFalse(self.p["guarded"])
        self.assertNotIn("sourceCheck",self.p)

    def test_fresh_and_tighter_clock_with_no_new_time(self):
        self.first()
        self.now=100.8
        self.deadline=158.
        self.assertTrue(self.read(sample(44,"b"),100.4))
        self.assertEqual(self.p["sourceCheck"],"reviewed")
        self.assertEqual(self.p["beforeSec"],43.2)
        self.assertEqual(self.p["preflightMs"],800.)
        self.assertEqual(self.p["sourceReview"]["gapMs"],400.)
        self.live.guard.check.assert_called()

    def test_identical_local_slot_wrong_order_and_timeouts(self):
        self.first()
        self.now=101.9
        a=sample()
        a["hint"]["frameHash"]="f"*64
        for obs,at in ((a,100.4),(sample(),100.4),(sample(45,"b"),100.4),
                       (sample(42,"b"),100.4),(sample(43,"b"),100.01),
                       (sample(43,"b"),101.6),(None,100.6)):
            with self.assertRaises(RuntimeError):
                self.read(obs,at)
            self.assertFalse(self.p["guarded"])
        self.deadline=118.
        with self.assertRaises(RuntimeError):
            self.read(sample(43,"b"),100.8)

    def test_cannot_reuse_another_game_uid_or_target(self):
        self.first()
        self.now=100.9
        for key,val in (("uid",18),("row",7),("col",8),("round",9),("count",6),("stage","changed"),
                        ("modeId","mode_multi_normal"),("sourceIndex",2),("id","other")):
            with patch.dict(self.current,{key:val}), self.assertRaises(RuntimeError):
                self.read(sample(43,"b"),100.4)
        for key,val in (("holdings_round",9),("game",2)):
            with patch.object(self.live.state,key,val),self.assertRaises(RuntimeError):
                self.read(sample(43,"b"),100.4)
        self.assertFalse(self.p["guarded"])

    def test_no_review_near_window_or_after_stop(self):
        self.deadline=117.
        with self.assertRaises(RuntimeError):
            self.read(sample(),100.)
        self.deadline=144.
        self.first()
        self.now=100.8
        self.live.guard.check.side_effect=RuntimeError("STOP")
        with self.assertRaisesRegex(RuntimeError,"STOP"):
            self.read(sample(43,"b"),100.4)
        self.assertFalse(self.p["guarded"])

    def test_fresh_native_can_recover_after_animation(self):
        self.first()
        self.now=100.8
        self.live.reader=Mock()
        obs=dict(sample(43), hint=None)
        with patch.object(guard,"_read",return_value=obs),patch.object(guard.review,"fresh_native") as fresh:
            fresh.return_value=False
            with self.assertRaises(RuntimeError):
                self.check.observe(NS(image=object()),100.4)
            fresh.return_value=True
            self.check.observe(NS(image=object()),100.4)
        self.assertEqual(self.p["sourceCheck"],"native")
        self.assertNotIn("sourceReview",self.p)

    def test_review_evidence_tampering_and_legacy(self):
        self.first()
        self.now=100.8
        self.read(sample(43,"b"),100.4)
        def verify(p):
            audit._source_proof(p,MODE,OPERATOR,8,17,(9,9),7,43,125)
        verify(self.p)
        verify(dict(sourceCheck="native"))
        for bad in ({},dict(sourceCheck="reviewed"),dict(self.p,sourceCheck="native")):
            with self.assertRaises(audit._MissingProof):
                verify(bad)
        for part,key,value in (("second","uid",16),("first","seconds",99),("second","seconds",42),
                               ("first","count",6),("first","row",7),("second","tile",OPERATOR),
                               ("second","hint",hint("a")),("first","modeId","other"),
                               ("first","stage","wrong"),("first","round",10.)):
            p=deepcopy(self.p)
            p["sourceReview"][part][key]=value
            with self.assertRaises(audit._MissingProof):
                verify(p)
        for gap in (1,True,float("nan"),801,1500):
            with patch.dict(self.p["sourceReview"],gapMs=gap),self.assertRaises(audit._MissingProof):
                verify(self.p)

    def test_picker_already_covered_by_same_frame_obstruction(self):
        rules={}
        for name in ("SCENE","PREP"):
            rules.update(json.loads((KIT/f"resource/pipeline/{name}.json").read_text(encoding="utf-8-sig")))
        self.assertIn("Screen.PrepHud",rules["Scene.BoardVisible"]["all_of"])
        self.assertIn("Rest.Text",rules["Screen.PrepHud"]["all_of"])
        self.assertIn("Scene.DirectionPicker",rules["Scene.Obstruction"]["any_of"])
        self.assertEqual(rules["Scene.DirectionPicker"]["all_of"],["Rest.Text","Board.FacingCancelIcon"])


def frames(app,ctrl,resources,model,logs):
    """R7 synthetic ledger at R10. Never claim a full sequence of real screenshots."""
    from harness.screen import native,deploy
    import desktop_bench as bench
    from PIL import Image
    import numpy as np
    images={}
    resize=native.OfflineController(np.zeros((1080,1920,3),dtype=np.uint8))
    assert resize.set_screenshot_target_long_side(1280) and resize.post_connection().wait().succeeded
    for key in ("r9late","clear"):
        with Image.open(ROOT/".runtime/trial10"/f"joint034-{key}.png") as img:
            resize.image=np.asarray(img.convert("RGB"))[:,:,::-1].copy()
        images[key]=resize.post_screencap().wait().get().copy()
    assert app.command["to"]==dict(area="board",row=9,col=9)
    app.state.round=app.state.clock_round=app.state.prep_round=app.state.holdings_round=10
    app.model_state["match"]["round"]=10
    app.row["round"]=10
    app._move_request["round"]=10
    p=guard._request(app)
    assert p["id"]==OPERATOR and p["sourceIndex"]==8
    events=[]
    # A single Maa swipe emits many intermediate TouchMove positions.
    ctrl.playback=lambda *args:events.append(args) or sum(a[0]=="TouchDown" for a in events)<=2
    assert resources.override_pipeline({"Board.Deploy":{"next":["Board.Begin"]}})
    slot, tile, text, read=bench.source_slot,guard._tile,native.Frame.text,guard._read
    center=deploy.tile_point(app.board_calibration(p["stage"]),9,9)
    report=dict(deviceInputs=0,offline=True,realLiveTest=False,verifiedLive=False,
                synthetic=["R7 ledger reused at R10","positive replay clock","picker","postflight hand/tile/count"],
                nativeChecks=["mode","round","preflight hand and tile","remaining slots","obstructions"],
                trials={})
    for case in ("duplicate","clockJump","rewind","short","scripted"):
        app.state.dirty_areas=[]
        app.state._deadline=perf_counter()+64
        events.clear()
        trail=[]
        ctrl.image=images["clear" if case=="rewind" else "r9late"]
        def observe(*args,**kw):
            obs=read(*args,**kw)
            trail.append(obs)
            if len(trail)==1 and case not in ("duplicate","short"):
                ctrl.image=images["r9late" if case=="rewind" else "clear"]
            return obs
        def ocr(frame,name,**kw):
            if name=="Screen.PrepSeconds" and case in ("short","scripted"):
                return "17" if case=="short" else ("44" if not trail else "43")
            if name=="Screen.DeployCollapsed" and events:
                return "0"
            return text(frame,name,**kw)
        def source(reader,image,index):
            return dict(screenSlot=8,status="empty") if events else slot(reader,image,index)
        def target(*args):
            return p["id"] if events else tile(*args)
        error=None
        with (patch.object(guard,"_read",observe),patch.object(native.Frame,"text",ocr),
              patch.object(bench,"source_slot",source),patch.object(guard,"_tile",target),
              patch.object(deploy.DeployRecognition,"facing_anchor",return_value=center),
              patch.object(deploy,"facing_outline_center",return_value=center)):
            try:
                app.io_move()
            except RuntimeError as exc:
                error=str(exc)
        proof=deepcopy(app.row["moveProof"])
        print(case, error, [v and v["seconds"] for v in trail], events[:1], flush=True)
        report["trials"][case]=dict(observations=trail,error=error,events=list(events),proof=proof)
        if case!="scripted":
            assert error and not events and not proof["guarded"]
            assert app.track.hand[8].id==OPERATOR and app.track.deployed_chess_count()==7
            if case=="rewind":
                # The rising HUD aborts the read before the second source lookup.
                assert "回退" in error
            assert len(trail)==(1 if case in ("short","rewind") else 2) and all(v and v["hint"] for v in trail)
        else:
            assert error is None and proof["sourceCheck"]=="reviewed" and proof["gesture"]
            assert proof["observedAfterCount"]==8 and proof["targetId"]==OPERATOR
            assert sum(a[0]=="TouchDown" for a in events)==2 and app.track.hand[8] is None
            assert app.track.board["9,9"].uid==p["uid"]
            audit._source_proof(proof,MODE,OPERATOR,8,p["uid"],(9,9),7,43,125)
        assert ctrl.taps==0 and app.tasker.screen_recognizers.desktop_move is None
    folder=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment052"))/"source-review"
    folder.mkdir(exist_ok=True,parents=True)
    (folder/("source.json" if APP==ROOT else "bundle.json")).write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    if "--frames" in sys.argv:
        from test_desktop_shop_step import replay
        replay(frames)
    else:
        unittest.main()
