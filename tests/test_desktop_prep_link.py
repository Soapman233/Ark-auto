"""Use original screens with controlled ordering. The controller rejects every input."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PRIOR = __name__ == "__main__" and sys.argv[1:] == ["--prior"]
APP = ROOT/"dist/ArkAuto-Joint049-win-x64" if PRIOR else Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
MODE = "mode_multi_funny"
ENTRY = "Screen.ReadPreparation"


class PrepLinkTests(unittest.TestCase):
    def setUp(self):
        from desktop_prep_link import PrepLink, remember

        class Read:
            def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
                self.calls.append((screen_tasks,entry))
                return self.reader.read(self.frame)

        class Session(PrepLink,Read):
            pass

        live = self.live = Session()
        live.state = NS(round=3,mode_id=MODE,game=1,clock_round=4,_deadline=perf_counter()+45)
        live.calls = []
        live.start_prep_timer = Mock()
        live.guard = NS(check=Mock())
        live.frame = NS(scene=Mock(return_value="preparation"),
                        rows=Mock(return_value=[NS(text="标准模拟",score=.99)]),
                        text=Mock(return_value="30"))
        self.observation = dict(config=dict(modeId=MODE),match=dict(round=4))
        self.original = Mock(return_value=self.observation)
        live.reader = NS(read=self.original)
        self.remember = lambda first,second: remember(live,(1,MODE,4,perf_counter(),first),second)
        self.remember(73,66)

    def test_consumed_once_only_after_full_read(self):
        live = self.live
        self.assertIs(live.read_observation(entry=ENTRY),self.observation)
        self.assertIs(live.reader.read,self.original)
        self.assertIsNone(live._desktop_first_prep)
        self.assertEqual(live.start_prep_timer.call_args.args[::2],(4,30))
        live.read_observation(entry=ENTRY)
        live.frame.rows.assert_called_once()
        live.start_prep_timer.assert_called_once()

    def test_opening_reward_and_non_joint_reads_unchanged(self):
        live = self.live
        link = live._desktop_first_prep
        live.frame.scene.return_value = "equipmentSelection"
        for entry in ("ReadScreen","Screen.ReadRoster"):
            live.read_observation(entry=entry)
            self.assertIs(live._desktop_first_prep,link)
        live._desktop_first_prep = None
        live.read_observation(entry=ENTRY)
        live.frame.scene.assert_not_called()
        live.start_prep_timer.assert_not_called()
        self.assertEqual(len(live.calls),3)

    def test_missing_seconds_retain_old_deadline(self):
        for first,second in ((73,None),(None,65),(73,65)):
            self.remember(first,second)
            self.live.frame.text.return_value = ""
            self.live.read_observation(entry=ENTRY)
            self.live.start_prep_timer.assert_not_called()

    def test_reject_rewind_relative_to_lower_snapshot(self):
        self.live.frame.text.return_value = "67"
        with self.assertRaisesRegex(RuntimeError,"倒计时回退"):
            self.live.read_observation(entry=ENTRY)
        self.assertIsNotNone(self.live._desktop_first_prep)
        self.live.start_prep_timer.assert_not_called()

    def test_reject_changed_state_or_invalid_clock_before_read(self):
        for fields in (dict(mode_id="mode_multi_normal"),dict(game=2),dict(round=5),
                       dict(clock_round=3),dict(_deadline=None),dict(_deadline=float("nan"))):
            with patch.dict(vars(self.live.state),fields):
                with self.assertRaisesRegex(RuntimeError,"状态已变化"):
                    self.live.read_observation(entry=ENTRY)
        self.assertEqual(self.live.calls,[])

    def test_wrong_scene_or_foreign_mode_preempts_card_read(self):
        self.live.frame.scene.return_value = "bondDetail"
        with self.assertRaisesRegex(RuntimeError,"画面"):
            self.live.read_observation(entry=ENTRY)
        self.live.frame.scene.return_value = "preparation"
        self.live.frame.rows.return_value = [NS(text="入门协议",score=.999)]
        with self.assertRaisesRegex(RuntimeError,"多人模式"):
            self.live.read_observation(entry=ENTRY)
        self.assertIs(self.live.reader.read,self.original)
        self.original.assert_not_called()

    def test_receipt_must_match_before_state_can_change(self):
        for field,change in (("match",dict(round=9)),("match",dict(round=4.0)),("config",dict(modeId=None))):
            with patch.dict(self.observation[field],change):
                with self.assertRaisesRegex(RuntimeError,"回合或模式"):
                    self.live.read_observation(entry=ENTRY)
        self.live.start_prep_timer.assert_not_called()

    def test_stop_before_commit_preserves_reader_and_link(self):
        self.live.guard.check.side_effect = [None,RuntimeError("stop")]
        with self.assertRaisesRegex(RuntimeError,"stop"):
            self.live.read_observation(entry=ENTRY)
        self.assertIs(self.live.reader.read,self.original)
        self.assertIsNotNone(self.live._desktop_first_prep)
        self.live.start_prep_timer.assert_not_called()


class ShopContinuation(unittest.TestCase):
    def setUp(self):
        from desktop_prep_link import PrepLink
        class Port:
            def io_reward_submit(self,*args):
                return self.receipt

            def read_observation(self, **kw):
                return self.reader.read(self.frame)

            def prep_deadline(self):
                return self.state._deadline

            def start_prep_timer(self,rnd,started,seconds):
                self.state._deadline=min(self.state._deadline,started+seconds)

        class Worker(PrepLink,Port):
            pass
        w=self.live=Worker()
        w.clock=object()
        w.state=NS(game=3,mode_id=MODE,round=3,clock_round=3,prep_round=2,
                   _deadline=perf_counter()+60,reconnecting=False,check_prep_time=Mock())
        w.req={"mode":"joint"}
        w.gd=NS(mode={"rounds":{"3":{"prepTime":65}}})
        w.a=NS(multi=True)
        w.guard=NS(check=Mock())
        w.facts=dict(multi=True,previous="Prep.ShopNext")
        w.frame=NS(scene=lambda:"preparation",text=lambda *a,**kw:"18",
                   rows=lambda *a,**kw:[NS(text="标准模拟",score=.999)])
        w.reader=NS(read=Mock(return_value=dict(match={"round":3},config={"modeId":MODE})))
        w.offer=dict(id="same")
        w.receipt=dict(submitted=True,round=3,id="same")

    def test_initial_free_pick_allows_one_read_before_plan(self):
        w=self.live
        w.io_reward_submit("recruitment reward",False)
        w.read_observation(entry=ENTRY)
        self.assertLessEqual(w.prep_deadline()-perf_counter(),18)
        with self.assertRaises(RuntimeError):
            w.read_observation(entry=ENTRY)
        w.reader.read.assert_called_once()

    def test_initial_pick_does_not_cover_another_game_or_receipt(self):
        for change in ("game","submitted","id","round","phase","consume"):
            with self.subTest(change=change):
                self.setUp()
                w=self.live
                if change in w.receipt:
                    w.receipt[change]=None
                if change in ("phase","consume"):
                    with self.assertRaisesRegex(RuntimeError,"装备奖励"):
                        w.io_reward_submit("equipment reward" if change=="phase" else "recruitment reward",change=="consume")
                else:
                    w.io_reward_submit("recruitment reward",False)
                if change=="game": w.state.game+=1
                with self.assertRaises(RuntimeError):
                    w.read_observation(entry=ENTRY)
                w.reader.read.assert_not_called()

    def test_stale_clock_cannot_update_a_later_round(self):
        w=self.live
        w.state.prep_round=3
        old=w.prep_deadline()
        def changed(*args):
            w.state.game+=1
            return dict(match={"round":3},config={"modeId":MODE})
        w.reader.read.side_effect=changed
        with self.assertRaises(RuntimeError):
            w.read_observation(entry=ENTRY)
        self.assertEqual(w.prep_deadline(),old)


def replay(*, shop=False, baseline=False):
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.live import Live
    from harness.catalog import load, NEWSIM_CATALOG
    from harness.core.checkpoint import GameState
    from harness.core.execution import PrepCutoff
    from harness.core.track import Track
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController, Frame
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers
    from harness.screen import live_bridge
    from desktop_shop_recovery import ShopRecovery
    from desktop_worker import DesktopLive
    from desktop_facing import FacingGuard
    from desktop_move_guard import MoveGuard
    from desktop_draft import JointDraftMixin
    from desktop_joint import JointTiming
    from desktop_solo_perf import SoloPerf
    from desktop_fastview import FastView
    from desktop_probe import decode_frame
    from ladder_performance import install_field_budget
    import desktop_terrain
    import desktop_text
    import desktop_recovery
    if not PRIOR:
        from desktop_prep_link import PrepLink
        assert issubclass(DesktopLive, PrepLink)

    files = {s:"joint034-"+s for s in ("r4c","mid3","9mid")}
    if shop:
        files["bought"]="joint034-bought"
    images = {k:decode_frame(ROOT/".runtime/trial10"/(file+".png")) for k,file in files.items()}

    class Passive(OfflineController):
        inputs = 0

        def screencap(self):
            self.log.append(dict(task=self.task, image=self.current))
            return images[self.current]

        def refuse(self,*_):
            self.inputs += 1
            return False

        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    gd = (load(NEWSIM_CATALOG) if shop else load()).for_mode(MODE)
    slots = read_json(KIT/"calib/slots.json")

    class Worker(DesktopLive,ShopRecovery,FacingGuard,MoveGuard,JointDraftMixin,JointTiming,SoloPerf,FastView,Live):
        def __init__(self):
            self.state = GameState(game=7,round=3,prep_round=3,mode_id=MODE,stage_id="act3autochess_m01")
            self.slots,self.catalog_dir,self.gd = slots,CATALOG,gd
            self.track = Track(gd)
            self.reader = Reader(CATALOG,slots)
            # Live.use_mode normally pins these two hints throughout the game.
            self.reader.mode_id_hint,self.reader.stage_hint = MODE,self.state.stage_id
            self.save,self.log,self.publish = Mock(),Mock(),Mock()
            self.tasker,self.guard,self.clock = port,NS(check=Mock()),object()
            self.req = dict(mode="joint",modeId=MODE)
            self.a = NS(multi=True,save_battle_layout=False,field_check=False)
            self.facts = dict(start="current",hasCheckpoint=False,loop=False,multi=True,confirm=False,
                              previous="PrepCutoff",sceneChanged=False,limit=False,collected=False,
                              fullScan=False,rewardKind=None,rewardEffect=None)
            self._observation = None

        def io_snapshot(self):
            ctrl.task = "Observe.Scene"
            super().io_snapshot()
            self.initial_deadline = self.state._deadline

        def io_shop_entry(self,entry):
            ctrl.task = entry
            super().io_shop_entry(entry)

        def io_read(self,entry):
            assert entry == ENTRY
            ctrl.current,ctrl.task = ctrl.final,entry
            super().io_read(entry)

        def step(self):
            self.facts["screen"] = "unknown"
            self.facts["previous"] = live_bridge.dispatch(self,"Live.Step",self.facts)
            assert self.facts["previous"] == "Live.Yield" and session.desktop_wait_owner is None

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    desktop_terrain.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    # Run through io_read and its normal state update, then yield before economic input.
    assert resource.override_pipeline({"Prep.Read":dict(next=["Live.Yield"])})
    ctrl = Passive(images["r4c"])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource,ctrl)
    session = port.screen_recognizers = SessionRecognizers(resource)
    assert all(desktop_text.warm_joint(port).values())
    desktop_recovery.install(lambda:None)
    if shop:
        sys.path.append(str(ROOT/"tests"))
        from replay_shop_clock import compare
        return compare(Worker,ctrl,Frame,session,files,ROOT,APP,baseline)
    cases = {}
    native = Frame.rows

    def run(label,final="r4c",inject=None):
        live = Worker()
        ctrl.task,ctrl.current,ctrl.final,ctrl.log = "Battle.WaitBattle","r4c",final,[]
        row = cases[label] = dict(final=final,injected=inject,captures=ctrl.log)
        def rows(frame,name,**kw):
            if ctrl.task == ENTRY and inject is not None:
                if name=="Screen.PrepSeconds" and inject!="mode":
                    return [] if inject=="blank" else [NS(text=str(inject),score=.999)]
                if name=="Screen.Mode" and inject=="mode":
                    return [NS(text="入门协议",score=.999)]
            return native(frame,name,**kw)
        with desktop_text.joint_observations(), patch.object(Frame,"rows",rows):
            live.step()
            assert live.publish.call_args.kwargs["battleEnded"] is True
            try:
                live.step()
            except (RuntimeError, ValueError, PrepCutoff) as exc:
                row.update(error=str(exc),errorType=type(exc).__name__)
        assert not ctrl.inputs and session.desktop_wait_owner is None
        assert "read" not in vars(live.reader)
        assert ctrl.log[-1]["task"]==ENTRY and live._observation["round"]==4
        now = perf_counter()
        row.update(round=live.state.round,clockRound=live.state.clock_round,
                   observation=live._observation,marginSec=round(live.state._deadline-now,3),
                   changeSec=round(live.state._deadline-live.initial_deadline,3))
        if getattr(live,"observed",None):
            row.update(funds=live.observed["self"]["funds"],mode=live.observed["config"]["modeId"])
        print(label,row,flush=True)
        return row

    ok = run("sameFrame")
    assert ok["round"]==ok["clockRound"]==4 and ok["mode"]==MODE and ok["funds"]==8
    assert 0<ok["marginSec"]<=73 and ok["changeSec"]==0 and not ok.get("error")
    leap = run("laterRound","9mid")
    older = run("previousRound","mid3")
    wrong = run("foreignMode",inject="mode")
    stale = run("countdownRewind",inject=80)
    shorter = run("countdownShorter",inject=16)
    absent = run("countdownBlank",inject="blank")
    assert absent["clockRound"]==absent["round"]==4 and absent["changeSec"]==0
    if PRIOR:
        assert leap["clockRound"]==leap["round"]==9 and older["clockRound"]==older["round"]==3
        assert wrong["mode"]==MODE and stale["round"]==4 and shorter["marginSec"]>16
        assert all(not r.get("error") for r in cases.values())
    else:
        assert all("回合或模式不一致" in r["error"] for r in (leap,older))
        assert "多人模式" in wrong["error"] and "倒计时回退" in stale["error"]
        for r in (leap,older,wrong,stale):
            assert r["round"]==3 and r["clockRound"]==4 and r["changeSec"]==0 and "funds" not in r
        assert shorter["round"]==4 and 0<shorter["marginSec"]<=16
        expired = run("countdownZero",inject=0)
        assert expired["errorType"]=="PrepCutoff" and expired["marginSec"]<=0
    assert ctrl.inputs==0
    doc = dict(offline=True,deviceInputs=0,liveMatch=False,prior=PRIOR,
               version=APP.name,sourceFiles=files,scriptedTransitions=True,
               script="PrepCutoff R3 -> WaitBattle R4c -> Observe R4c -> Shop.EnterExpanded R4c -> Prep.Read -> Live.Yield",
               staticFrames=True,stopBeforeDecision=True,
               injection="Only during Screen.ReadPreparation. mode replaces OCR label, integers replace seconds and blank removes the seconds OCR.",
               moduleHashes={file:sha256((APP/"tools"/file).read_bytes()).hexdigest()
                             for file in ("desktop_worker.py","desktop_recovery.py","desktop_prep_link.py")
                             if (APP/"tools"/file).exists()},cases=cases)
    destination = Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment050"))/"prep-link"
    destination.mkdir(exist_ok=True,parents=True)
    name = "prior.json" if PRIOR else "source.json" if ROOT==APP else "bundle.json"
    (destination/name).write_text(json.dumps(doc,indent=2,ensure_ascii=False)+"\n",encoding="utf8")


if __name__ == "__main__":
    if sys.argv[1:] in (["--shop"],["--shop-prior"]):
        replay(shop=True,baseline=sys.argv[1]=="--shop-prior")
    elif sys.argv[1:] in (["--frames"],["--prior"]):
        replay()
    else:
        unittest.main()
