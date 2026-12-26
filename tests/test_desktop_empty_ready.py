"""Offline empty-board guard. Archived HUDs, scripted transitions, no model inference."""
from copy import deepcopy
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
from desktop_worker import DesktopLive, JointClock

MODE = "mode_multi_funny"
STAGE = "act3autochess_m01"


class Sink:
    def ready_battle(self, view, *, screen_tasks=None):
        self.sent.append((view, screen_tasks))
        return "submitted"


class Client(DesktopLive, Sink):
    def __init__(self, tracked=1):
        self.guard, self.sent, self.facts = Mock(), [], {}
        self.a = NS(multi=True)
        self.state = NS(round=1, game=7, mode_id=MODE, stage_id=STAGE, band_id="band_amiya",
                        prep_round=1, dirty_areas=[], _deadline=None)
        self.observed = dict(config=dict(modeId=MODE), match=dict(round=1, stageId=STAGE),
                             self=dict(deployCap=8, deployCount=1, canReady=True))
        self.model_state = deepcopy(self.observed)
        self.track = NS(deployed_chess_count=lambda:tracked)


class EmptyReady(unittest.TestCase):
    def blocked(self, live, view):
        with self.assertRaisesRegex(RuntimeError, "未提交多人就绪"):
            live.ready_battle(view)
        self.assertEqual(live.sent, [])
        self.assertIsNone(live._ready_started)
        self.assertFalse(hasattr(live, "_ready_attempt"))

    def test_stale_tracker_positive_does_not_override_current_hud(self):
        for value in (0, -1, None, True, 1., "1", 9):
            live = Client()
            live.model_state["self"]["deployCount"] = value
            self.blocked(live, live.model_state)
        live = Client()
        live.observed["self"]["deployCount"] = 0
        self.blocked(live, live.model_state)
        live.end = NS(st=deepcopy(live.model_state))
        self.blocked(live, live.end.st)

    def test_stale_view_wrong_round_mode_and_stage(self):
        live = Client()
        for section, key, value in (("config", "modeId", "mode_multi_abyss"), ("match", "round", 2),
                                    ("match", "round", True), ("match", "stageId", "act3autochess_m02"),
                                    ("self", "deployCap", None)):
            view = deepcopy(live.observed)
            view[section][key] = value
            self.blocked(live, view)
        self.blocked(live, {})

    def test_zero_tracker_blocks_model_even_with_a_positive_count(self):
        live = Client(0)
        self.blocked(live, live.model_state)
        self.blocked(live, live.observed)
        live.track = NS(deployed_chess_count=lambda:1)
        self.assertEqual(live.ready_battle(live.model_state, screen_tasks="offline"), "submitted")
        self.assertEqual(live.sent, [(live.model_state, "offline")])

    def test_scan_before_sync_requires_current_full_hud(self):
        live = Client(0)
        live.state.prep_round = None
        live.observed["self"]["deployCount"] = 8
        live._scan_identity = (6, MODE, live.state.band_id)
        self.blocked(live, live.observed)
        live._scan_identity = (7, MODE, live.state.band_id)
        self.blocked(live, live.model_state)
        live.observed["self"]["deployCount"] = 0
        self.blocked(live, live.observed)
        live.observed["self"]["deployCount"] = 8
        self.assertEqual(live.ready_battle(live.observed), "submitted")

    def test_verified_rank_recovery_uses_its_own_hud(self):
        live = Client(0)
        live.state.dirty_areas = ["board"]
        live.facts.update(holdingsApplied=False)
        last = deepcopy(live.observed)
        live._fallback_key = (6, 1)
        self.blocked(live, last)
        live._fallback_key = (7, 1)
        self.blocked(live, live.model_state)
        last["self"]["deployCount"] = 0
        self.blocked(live, last)
        last["self"]["deployCount"] = 1
        self.assertEqual(live.ready_battle(last), "submitted")

    def test_guard_checks_stop_first_and_leaves_solo_alone(self):
        live = Client(0)
        live.guard.check.side_effect = RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            live.ready_battle({})
        live.guard.check.side_effect = None
        live.a.multi = False
        self.assertEqual(live.ready_battle({}), "submitted")


def replay():
    sys.argv = sys.argv[:1]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2",OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers
    from harness.screen.read import CATALOG,Reader,read_screen
    from harness.screen import flow
    from harness.live import Live
    from harness.catalog import load
    from harness.core.checkpoint import GameState
    from harness.core.track import Track,Piece
    from harness.adapters.alpha import AlphaBackend
    from desktop_probe import decode_frame
    from ladder_performance import install_field_budget
    import desktop_text
    import desktop_recovery

    class Recorder(OfflineController):
        def screencap(self):
            key = self.after if self.taps else self.first
            self.caps.append(key)
            return images[key]
        def click(self,x,y,*_):
            self.taps.append([x,y])
            return len(self.taps)==1
        def touch_down(self,contact,x,y,*_):
            return self.click(x,y)
        def touch_up(self,*_):
            return True

    gd=load().for_mode(MODE)
    slots=read_json(KIT/"calib/slots.json")
    class Worker(DesktopLive,Live):
        def __init__(self,st):
            rnd=st["match"]["round"]
            self.state=GameState(game=7,round=rnd,prep_round=rnd,mode_id=MODE,
                                 stage_id=st["match"]["stageId"],band_id="band_amiya")
            self.slots,self.catalog_dir,self.gd=slots,CATALOG,gd
            self.save,self.log,self.publish=Mock(),Mock(),Mock()
            self.reader=Reader(CATALOG,slots)
            self.tasker,self.guard,self.clock=port,NS(check=Mock()),JointClock()
            self.req=dict(mode="joint",modeId=MODE)
            self.a=NS(multi=True,save_battle_layout=False,field_check=False)
            self.facts=dict(screen="preparation",multi=True)
            self.stages=read_json(CATALOG/"stages.json")
            self.track=Track(gd)
            self.mode="auto"
            self.rules=NS(command_end=lambda _:None)
            self.sc=None
            self.backend=AlphaBackend(None)
            self.observed=st
            self.model_state={**st,"self":{**st["self"],**self.track.to_screen()["self"]}}
            self.row=dict(command=dict(name="move"))
            self.command=self.row["command"]
            self._shop_open=True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_on_error(False)
    Tasker.set_save_draw(False)
    install_field_budget(2)
    files={s:ROOT/".runtime/trial10"/f"joint034-{s}.png" for s in ("attach","bought","r1b","mid3","r3end")}
    images={k:decode_frame(v) for k,v in files.items()}
    ctrl=Recorder(images["attach"])
    ctrl.first,ctrl.caps,ctrl.taps="attach",[],[]
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    resource=Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    port=Tasker()
    assert port.bind(resource,ctrl)
    port.screen_recognizers=SessionRecognizers(resource)
    assert all(desktop_text.warm_joint(port).values())
    desktop_recovery._install_ready(flow,lambda:None)
    states={}
    with desktop_text.joint_observations():
        for key in ("attach","bought","mid3"):
            ctrl.first=key
            hud=flow.observe_snapshot(port)
            st=read_screen(port,Reader(CATALOG,slots))
            assert st["config"]["modeId"] == MODE and st["match"]["stageId"] == STAGE
            assert hud["round"] == st["match"]["round"] and st["self"]["deployCap"] == 8
            states[key]=(hud,st)
    assert not ctrl.taps


    cases={}
    for key,route in (("attach","end"),("bought","cycle"),("mid3","deployed")):
        hud,st=states[key]
        live=Worker(st)
        if route=="deployed":
            for i in range(st["self"]["deployCount"]):
                live.track.board[f"0,{i}"]=Piece(i+1,"chess","chess_char_1_10_a")
        if key=="bought":
            live.track.hand[9]=Piece(1,"chess","chess_char_1_10_a")
        live.model_state["self"].update(live.track.to_screen()["self"])
        ctrl.first,ctrl.after,ctrl.caps,ctrl.taps=key,("r1b" if key!="mid3" else "r3end"),[],[]
        live.start_prep_timer(hud["round"],perf_counter(),hud["prepSeconds"])
        case=cases[key]=dict(route=route,round=hud["round"],seconds=hud["prepSeconds"],funds=st["self"]["funds"],
                             deployed=st["self"]["deployCount"],tracked=live.track.deployed_chess_count(),
                             captures=ctrl.caps,inputs=ctrl.taps)
        try:
            if route=="end":
                live.command=live.row["command"]=dict(name="end")
                live.io_end()
                live.io_end_plan()
                live.io_end_roster()
                live.io_end_layout()
                case["layout"]=live.end.receipts["layout"]
                live.io_end_ready()
                case["receipt"]=live.end.receipts["ready"]
            else:
                if route=="cycle":
                    live.io_move_cycle()
                live.io_ready()
                case["receipt"]=live.log.call_args.args[0]["result"]
        except RuntimeError as error:
            case["error"]=str(error)
        print(key, case, flush=True)
        assert live.state.pending_action is None
        if key == "mid3":
            assert case["deployed"] == 2 and len(ctrl.taps) == 1
            assert case["receipt"]["readyProof"]["round"] == 3 and live.facts["screen"] == "battle"
        else:
            assert case["deployed"] == 0 and not ctrl.caps and not ctrl.taps
            assert "未提交多人就绪" in case["error"] and live.state.prep_round == 1
            assert live.facts["screen"] == "preparation" and not hasattr(live, "_ready_attempt")
    assert cases["attach"]["layout"]["actions"] == []
    assert cases["bought"]["seconds"] == 8 and cases["bought"]["funds"] == 0
    out = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment051"))/"empty-ready"
    out.mkdir(exist_ok=True, parents=True)
    report = dict(offline=True, deviceInputs=0, scriptedTransitions=True, scriptedDecisions=True,
                  synthesizedTrack=True, policyInference=False, realLiveTest=False, cases=cases,
                  frames={path.name:sha256(path.read_bytes()).hexdigest() for path in files.values()},
                  workerSha256=sha256((APP/"tools/desktop_worker.py").read_bytes()).hexdigest())
    dest = out/("source.json" if APP == ROOT else "bundle.json")
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        replay()
    else:
        unittest.main()
