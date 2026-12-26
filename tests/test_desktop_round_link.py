"""Offline Live.Step replay. Captures are real, their transitions are scripted."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_recovery as recovery

MODE = "mode_multi_funny"


class RoundLink(unittest.TestCase):
    def setUp(self):
        self.link = (7,MODE,4,100.,73)
        self.owner = NS(state=NS(game=7,mode_id=MODE,round=3),start_prep_timer=Mock(),
                        gd=NS(mode={"rounds":{"4":{"prepTime":95}}}))
        self.snap = dict(screen="preparation",round=4,canReady=True,prepSeconds=71)
        self.frame = NS(rows=lambda *a,**k:[NS(text="标准模拟",score=.999)])

    def test_exact_handoff(self):
        for seconds in (73,70,0,None):
            recovery._verify_next_prep(self.owner,self.link,self.frame,dict(self.snap,prepSeconds=seconds))
        for patch in (dict(screen="operatorDetails"),dict(round=5),dict(round=4.),dict(canReady=False)):
            with self.assertRaisesRegex(RuntimeError,"不连续"):
                recovery._verify_next_prep(self.owner,self.link,self.frame,dict(self.snap,**patch))
        self.frame.rows = lambda *a,**k:[NS(text="入门协议",score=.999)]
        with self.assertRaisesRegex(RuntimeError,"多人模式"):
            recovery._verify_next_prep(self.owner,self.link,self.frame,self.snap)

    def test_game_and_mode_must_not_change_between_steps(self):
        for patch in (dict(game=8),dict(mode_id="mode_multi_normal"),dict(round=4)):
            owner = NS(state=NS(**{**vars(self.owner.state),**patch}))
            with self.assertRaisesRegex(RuntimeError,"不连续"):
                recovery._verify_next_prep(owner,self.link,self.frame,self.snap)

    def test_clock_needs_a_valid_source_and_cannot_rewind(self):
        for first,second in ((95,74),(None,73),(1,0),(0,None)):
            recovery._verify_next_prep(self.owner,(*self.link[:-1],first),self.frame,
                                       dict(self.snap,prepSeconds=second))
        for first,second in ((None,None),(96,73),(72,73),(None,96),(22,True),(1.2,0),(-1,0)):
            with self.assertRaisesRegex(RuntimeError,"倒计时"):
                recovery._verify_next_prep(self.owner,(*self.link[:-1],first),self.frame,
                                           dict(self.snap,prepSeconds=second))

    def observe(self,snapshot,terminal=True,guard=None):
        original = Mock(return_value=NS(detail=dict(snapshot=snapshot)))
        nav = NS(analyze=original)
        if getattr(self.owner,"_desktop_after_battle",None) is None:
            self.owner._desktop_after_battle = self.link
        session = NS(desktop_wait_owner=self.owner,_recognizers={"ArkNavigation":NS(active=nav)})
        def run(*args):
            nav.analyze(None,NS(custom_recognition_param='"snapshot"',image=self.frame))
            return NS(finished=lambda s:terminal and s=="Observe.Observed")
        flow = NS(run_task=run,Frame=lambda _,image:image)
        recovery._install_ready(flow,guard or Mock())
        try:
            flow.run_task(NS(screen_recognizers=session),"Observe.Scene")
        finally:
            self.assertIs(nav.analyze,original)

    def test_missing_second_read_keeps_original_timestamp_once(self):
        self.observe(dict(self.snap,prepSeconds=None))
        self.assertIsNone(self.owner._desktop_after_battle)
        self.owner.start_prep_timer.assert_called_once_with(4,100.,73)

    def test_disconnect_and_incomplete_read_preserve_clock_including_zero(self):
        self.link = (*self.link[:-1],0)
        self.observe(dict(self.snap,prepSeconds=0),terminal=False)
        self.assertIs(self.owner._desktop_after_battle,self.link)
        self.observe(dict(screen="disconnect"))
        self.assertIs(self.owner._desktop_after_battle,self.link)
        self.observe(dict(self.snap,prepSeconds=None))
        self.owner.start_prep_timer.assert_called_once_with(4,100.,0)
        self.assertIsNone(self.owner._desktop_after_battle)

    def test_no_timer_commit_on_rejection_stop_or_alternate_exit(self):
        self.observe(self.snap,terminal=False)
        for screen in ("disconnect","matchInterrupted","matchCompleted"):
            self.observe(dict(screen=screen))
        with self.assertRaisesRegex(ValueError,"不连续"):
            self.observe(dict(self.snap,round=8))
        with self.assertRaisesRegex(RuntimeError,"stop"):
            self.observe(self.snap,guard=Mock(side_effect=[None,RuntimeError("stop")]))
        self.owner.start_prep_timer.assert_not_called()


def replay(prior=False):
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from maa.resource import Resource
    from harness.live import Live
    from harness.catalog import load
    from harness.core.checkpoint import GameState
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers
    from harness.screen.device.hud import read_json
    from harness.screen.read import CATALOG, Reader
    from harness.screen import flow, live_bridge
    from desktop_worker import DesktopLive
    from desktop_probe import decode_frame
    import desktop_terrain
    import desktop_text
    from ladder_performance import install_field_budget

    files = {s:"joint034-"+s for s in ("attach","r1b","mid3","r3end","checkr4","r4b","r4c","clear","r9late")}
    files["training"] = "training034-f44"
    images = {k:decode_frame(ROOT/".runtime/trial10"/(name+".png")) for k,name in files.items()}

    class Recorder(OfflineController):
        def screencap(self):
            name = self.sequence[0]
            if len(self.sequence)>1:
                self.sequence.pop(0)
            self.captures.append(name)
            return images[name]

        def click(self,x,y,*_):
            self.taps.append(dict(capture=len(self.captures),frame=self.captures[-1],point=[x,y]))
            self.sequence = [self.battle]
            return len(self.taps)==1

        def touch_down(self,contact,x,y,*_):
            return self.click(x,y)

        def touch_up(self,*_):
            return True

    gd = load().for_mode(MODE)
    slots = read_json(KIT/"calib/slots.json")
    class Worker(DesktopLive,Live):
        def __init__(self,rnd):
            # Do not construct the native device or a policy.
            self.state = GameState(game=7, round=rnd, prep_round=rnd, mode_id=MODE,
                                   stage_id="act3autochess_m01")
            self.slots,self.catalog_dir,self.gd = slots,CATALOG,gd
            self.save,self.log,self.publish = Mock(),Mock(),Mock()
            self.reader = Reader(CATALOG,slots)
            self.tasker,self.guard,self.clock = port,NS(check=Mock()),object()
            self.req = dict(mode="joint",modeId=MODE)
            self.a = NS(multi=True, save_battle_layout=False, field_check=False)
            self.facts = dict(start="current",hasCheckpoint=False,loop=False,multi=True,confirm=False,
                              previous="Live.Yield",limit=False,collected=False,fullScan=False,
                              rewardKind=None,rewardEffect=None)

        def step(self):
            self.facts["screen"] = "unknown"
            assert live_bridge.dispatch(self,"Live.Step",self.facts)=="Live.Yield"
            assert session.desktop_wait_owner is None
            return self._observation

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    desktop_terrain.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    # Only shorten the wait on failing fixtures and stop before economic input.
    assert resource.override_pipeline({"Live.Preparation":dict(next=["Live.Yield"]),
        "Battle.Wave":dict(timeout=6000), "Battle.WaitingForTeam":dict(timeout=6000)})
    ctrl = Recorder(images["mid3"])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource,ctrl)
    session = port.screen_recognizers = SessionRecognizers(resource)
    module = recovery
    if prior:
        from importlib.util import spec_from_file_location,module_from_spec
        assert APP==ROOT
        spec = spec_from_file_location("previous_recovery",ROOT/"dist/ArkAuto-Joint048-win-x64/tools/desktop_recovery.py")
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
    module.install(lambda:None)
    cases = {}
    def run(key,rnd,after,next_image=None):
        ctrl.captures,ctrl.taps = [],[]
        live = Worker(rnd)
        row = cases[key] = dict(expected=rnd,inputs=ctrl.taps,captures=ctrl.captures)
        try:
            if rnd==3:
                ctrl.sequence,ctrl.battle = ["mid3"],"r3end"
                with desktop_text.joint_observations():
                    live.observed = live.read_observation()
                # This fixture checks the wait transition, not operator identity.
                assert live.observed["self"]["deployCount"] == 2
                live.track = NS(deployed_chess_count=lambda:2)
                live.start_prep_timer(rnd,perf_counter(),55)
                row["ready"] = live.ready_battle(live.observed)
                assert row["ready"]["readyProof"]["round"]==rnd and len(ctrl.taps)==1
                assert live.state.pending_action is None
                ctrl.sequence = [ctrl.battle,ctrl.battle,*after]
            else:
                # Start in battle instead of submitting an empty R1 board.
                # R9 starts directly at the first R10 HUD.
                live.facts["previous"],live.facts["sceneChanged"] = "PrepCutoff",False
                live._observation = None
                ctrl.sequence = ["r1b","r1b",*after] if rnd==1 else list(after)
            row["battle"] = live.step()
            live.facts["previous"] = "Live.Yield"
            assert live.publish.call_args.kwargs.get("battleEnded") is True
            if next_image is not None:
                ctrl.sequence = [next_image]
                row["next"] = live.step()
                row["clockRound"] = live.state.clock_round
                row["budgetSec"] = round(live.state._deadline-perf_counter(),3)
                if key=="r3to4":
                    with desktop_text.joint_observations():
                        obs = live.read_observation()
                    row["read"] = dict(mode=obs["config"]["modeId"],round=obs["match"]["round"],
                                      stage=obs["match"].get("stageId"),funds=obs["self"].get("funds"),
                                      deployCount=obs["self"].get("deployCount"))
        except (ValueError,RuntimeError) as exc:
            row["error"] = str(exc)
        assert session.desktop_wait_owner is None
        print(key,row,flush=True)
        return row

    ok = run("r3to4",3,["checkr4","r4b","r4c"],"r4c")
    assert ok["battle"]["round"]==3 and ok["battle"]["screen"]=="battle"
    assert ok["next"]["round"]==ok["clockRound"]==ok["read"]["round"]==4
    assert ok["read"]["mode"]==MODE and 0<ok["budgetSec"]<=73
    assert ok["read"]["deployCount"]==2 and ok["read"]["funds"]==8
    assert ok["read"]["stage"]=="act3autochess_m01"
    assert ok["ready"]["readyProof"]["hudSeconds"]==[18,18]
    assert len(ok["inputs"])==1 and "r4b" in ok["captures"]
    skip = run("skipAtWait",3,["clear"])
    wrong = run("trainingAtWait",1,["training"])
    assert "不连续" in skip["error"] and "多人模式" in wrong["error"]
    switched = run("skipAtObserve",3,["r4c"],"clear")
    older = run("staleAtObserve",9,["clear"],"r9late")
    newer = run("shorterAtObserve",9,["r9late"],"clear")
    assert newer["clockRound"]==10 and 0<newer["budgetSec"]<=43
    if prior:
        assert switched["clockRound"]==10 and older["budgetSec"]>100
    else:
        assert "不连续" in switched["error"] and "回退" in older["error"]
    for row in cases.values():
        assert len(row["inputs"])==int(row["expected"]==3)
    out = Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment049"))/"round-link"
    out.mkdir(exist_ok=True,parents=True)
    report = dict(offline=True,deviceInputs=0,scriptedTransitions=True,realLiveTest=False,sourceFiles=files,
                  recoverySha256=sha256(Path(module.__file__).read_bytes()).hexdigest(),
                  repeatedCapturesAreStatic=True,stoppedBeforeEconomicCommands=True,
                  r9Start="injected PrepCutoff immediately before R10 HUD",
                  cases=cases)
    dest = out/("prior.json" if prior else "source.json" if APP==ROOT else "bundle.json")
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    if sys.argv[1:] in (["--frames"],["--prior"]):
        replay("--prior" in sys.argv)
    else:
        unittest.main()
