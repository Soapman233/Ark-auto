"""Joint draft handoff tests. No device process is started or attached."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter, time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"),str(KIT)]
import desktop_draft as draft


def proof(mode, rnd):
    return dict(submitted=True,startedRound=rnd,readyProof=dict(modeId=mode,round=rnd,clicks=1,confirmedPrompt=False,
                signal="Battle.MultiReadyWaiting",hudSeconds=[13,12],clickBudgetMs=11500))


class Native:
    def ready_battle(self,*a,**kw):
        return self.receipt

    def io_snapshot(self):
        self.facts["screen"]=self.next_scene

    def draft_round(self,match,kind):
        return "native"


class Port(draft.JointDraftMixin,Native):
    def __init__(self):
        mode="mode_multi_funny"
        self.state=NS(mode_id=mode,game=0,round=8,clock_round=8,holdings_round=7,preview_round=7,
                      prep_round=None,reconnecting=False,pending_action=None,_deadline=None,
                      check_prep_time=Mock())
        self.a,self.req,self.clock=NS(multi=True),dict(mode="joint"),object()
        self.gd,self.multi_modes=NS(mode=dict(spRounds=[3,9])),{mode}
        self._ready_attempt=(0,8)
        self.guard,self.start_prep_timer=Mock(),Mock()
        self.receipt=proof(mode,8)
        self.facts=dict(screen="battle")
        self._observation=dict(screen="bountySelection",round=None)
        self.next_scene="specialSelection"

    def link(self):
        self.ready_battle({})
        self._draft_exit=(self._draft_ready,"bountySelection",perf_counter())
        self._draft_ready=None
        self.io_snapshot()


class DraftHandoff(unittest.TestCase):
    def test_verified_ready_only_after_skip(self):
        p=Port()
        self.assertIs(p.ready_battle({}),p.receipt)
        self.assertEqual(p._draft_ready,(0,p.state.mode_id,8))
        for field,invalid in (("round",9),("modeId","mode_multi_normal"),("clicks",2),("signal","disconnect"),
                              ("hudSeconds",[9,10]),("hudSeconds",[12]),("clickBudgetMs",3000),
                              ("clicks",True),("confirmedPrompt",None),("clickBudgetMs",12001)):
            p=Port()
            p.receipt["readyProof"][field]=invalid
            p.ready_battle({})
            self.assertIsNone(p._draft_ready,field)
        for name,value in (("reconnecting",True),("clock_round",9),("game",1),("holdings_round",8),
                           ("preview_round",8),("pending_action",{"action":"ready"})):
            p=Port()
            setattr(p.state,name,value)
            p.ready_battle({})
            self.assertIsNone(p._draft_ready,name)
        for key in ("readyProof","submitted","startedRound"):
            p=Port()
            del p.receipt[key]
            p.ready_battle({})
            self.assertIsNone(p._draft_ready,key)
        p=Port()
        p.gd.mode["spRounds"]=[3]
        p.ready_battle({})
        self.assertIsNone(p._draft_ready)

    def test_manual_battle_entry_and_interruption_do_not_authorize_a_draft(self):
        p=Port()
        p._ready_attempt=None
        p.ready_battle({})
        self.assertIsNone(p._draft_ready)
        p.io_snapshot()
        self.assertEqual(p.draft_round({},"bounty"),"native")
        for scene in ("disconnect","preparation","tacticSelection","battle","matchEnded"):
            p=Port()
            p.link()
            self.assertIsNotNone(p._draft_exit)
            p.next_scene=scene
            p.io_snapshot()
            p.next_scene="specialSelection"
            p.io_snapshot()
            with self.assertRaisesRegex(RuntimeError,"衔接中断"):
                p.draft_round({},"bounty")
            p.start_prep_timer.assert_not_called()

    def test_no_wait_or_reopen_after_an_unbound_banner(self):
        for scene in ("transition","decisionCollapsed"):
            p=Port()
            p.link()
            p.next_scene=scene
            with self.assertRaisesRegex(RuntimeError,"衔接中断"):
                p.io_snapshot()
            with self.assertRaisesRegex(RuntimeError,"衔接中断"):
                p.io_bounty_turn()
            self.assertIsNone(p._draft_exit)
            p.start_prep_timer.assert_not_called()

    def test_dropped_handoff_blocks_native_resume_and_turn_wait(self):
        for screen, (_, kind) in draft._SCREENS.items():
            for rnd in (8, 15, True, 9.0):
                p=Port()
                p.link()
                p._observation.update(screen=screen,round=rnd)
                p.io_snapshot()
                with self.assertRaisesRegex(RuntimeError,"衔接中断"):
                    p.draft_round(dict(round=9),kind)
                with patch.object(draft,"_run") as run, self.assertRaisesRegex(RuntimeError,"衔接中断"):
                    p.io_draft_encode("tactic")
                run.assert_not_called()
                p.start_prep_timer.assert_not_called()
                p.state.round=9
                self.assertEqual(p.draft_round({},kind),"native")

    def test_boundary_identifiers_after_ready_cannot_transfer_credit(self):
        for field in ("stage_id","band_id","_desktop_ready_epoch"):
            p=Port()
            p.link()
            setattr(p if field.startswith("_") else p.state,field,1)
            p.io_snapshot()
            self.assertIsNone(p._draft_exit)
            with self.assertRaisesRegex(RuntimeError,"衔接中断"):
                p.draft_round({},"bounty")
            p.start_prep_timer.assert_not_called()

    def test_one_use_only_and_original_timestamp(self):
        p=Port()
        p.link()
        entered=p._draft_exit[2]
        p.io_snapshot()
        self.assertEqual(p.draft_round({},"bounty"),9)
        p.start_prep_timer.assert_called_once_with(9,entered)
        with self.assertRaisesRegex(RuntimeError,"衔接中断"):
            p.draft_round({},"bounty")
        p.start_prep_timer.assert_called_once()

    def test_changed_context_or_visible_round_cannot_change_timer(self):
        for n in (8,10,9.0,True):
            p=Port()
            p.link()
            with self.assertRaises(RuntimeError):
                p.draft_round(dict(round=n),"bounty")
            p.start_prep_timer.assert_not_called()
        for attr,val in (("game",1),("mode_id","mode_multi_normal"),("round",9),
                         ("clock_round",9),("reconnecting",True),("_deadline",1)):
            p=Port()
            p.link()
            setattr(p.state,attr,val)
            with self.assertRaises(RuntimeError):
                p.draft_round({},"bounty")
            p.start_prep_timer.assert_not_called()
        p=Port()
        p.link()
        with self.assertRaises(RuntimeError):
            p.draft_round({},"supply")
        p.start_prep_timer.assert_not_called()

    def test_archived_hud_and_all_special_rounds(self):
        subprocess.run([str(KIT/"runtime/python.exe"),"-I","-B","-X","utf8",__file__,"--offline"],
                       check=True,timeout=45)


def replay(write=False):
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    sys.argv=sys.argv[:1]
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness import live as live_module
    from harness.live import Live
    from harness.catalog import load, NEWSIM_CATALOG
    from harness.core.checkpoint import GameState
    from harness.core.modes import MULTI_MODES
    from harness.screen import flow,native
    from harness.screen.session import SessionRecognizers
    from desktop_worker import DesktopLive
    from desktop_clock import PrepClock
    from desktop_joint import JointTiming
    from desktop_probe import decode_frame
    import desktop_recovery

    class Worker(DesktopLive,draft.JointDraftMixin,JointTiming,Live):
        multi_modes=MULTI_MODES
        def __init__(self,gd,rnd):
            self.gd=gd
            mode=gd.mode["modeId"]
            self.state=GameState(game=1,mode_id=mode,round=rnd,holdings_round=rnd-1,preview_round=rnd-1,
                                 band_id="band_amiya",stage_id="act3autochess_m01")
            self.req=dict(mode="joint",modeId=mode)
            self.a=NS(multi=True,field_check=False,save_battle_layout=False)
            self.facts=dict(screen="preparation",start="current",multi=True)
            self.guard,self.clock,self.track=Mock(),PrepClock(),NS(deployed_chess_count=lambda:8)
            self.tasker,self.slots=None,dict(buttons={})
            self.observed=dict(config=dict(modeId=mode),match=dict(stageId=self.state.stage_id,round=rnd),
                               self=dict(canReady=True,deployCap=8,deployCount=8,funds=6,
                                         shop=dict(level=4,rewardPhase=False,rewardPending=False)))
            self.save,self.log,self.publish=Mock(),Mock(),Mock()
            self._match_start_owed=False
            self.start_prep_timer(rnd,perf_counter(),13)
            self.io_ledger()
            assert self.facts["readyBeforeScan"] and self._scan_check["start"]
            self.io_budget_ready()
            assert self._draft_ready==(1,mode,rnd)

        def boss_clock(self,rnd):
            return None

        def flow(self,action,**kw):
            assert action=="ready-battle" and self.state.round==kw["expected_round"]
            self._ready_attempt=(self.state.game,self.state.round)
            return proof(self.state.mode_id,self.state.round)

    catalog=load(NEWSIM_CATALOG)
    rows=[]
    for mode in sorted(MULTI_MODES):
        gd=catalog.for_mode(mode)
        for n in gd.mode["spRounds"]:
            for screen,(scene,kind) in draft._SCREENS.items():
                live=Worker(gd,n-1)
                state=live.state
                snap=dict(screen=screen,round=None)
                def after(*args):
                    assert state._deadline is None and args[2]==n-1
                    state.prep_expires_at-=30
                    result=NS(finished=lambda k:k=="Scene.BattleExit",nodes=[NS(completed=True,recognition=None)])
                    with patch.object(native,"recognition_data",return_value=[dict(snapshot=snap)]):
                        draft.record_draft_exit(live,n-1,result)
                    return dict(startedRound=n-1,after=snap)
                with patch.object(flow,"wait_battle_result",after),patch.object(flow,"observe_snapshot",return_value=snap):
                    live.io_battle()
                    live.io_snapshot()
                assert live.facts["screen"]==scene and live._draft_exit and live._draft_ready is None
                inferred=live.draft_round({},kind)
                assert inferred==state.clock_round==n and state.round==n-1
                state.check_prep_time(kind)
                rows.append(dict(mode=mode,expected=n,kind=kind,inferred=inferred,
                                 margin=round(state._deadline-perf_counter(),3)))

    # Duplicate the unsafe sequence with the real native draft_round heuristic:
    # an interrupted handoff after skipping the R8 scan must never encode R8.
    refused=[]
    for margin in (-30,12):
        for invalid,displayed in (("transition",None),("bountySelection",None),("tacticSelection",15)):
            live=Worker(catalog.for_mode("mode_multi_funny"),8)
            live.state.disarm_prep_clock()
            live.state.prep_expires_at=time()+margin
            result=NS(finished=lambda k:k=="Scene.BattleExit",nodes=[NS(completed=True,recognition=None)])
            snap=dict(screen="tacticSelection",round=None)
            with patch.object(native,"recognition_data",return_value=[dict(snapshot=snap)]):
                draft.record_draft_exit(live,8,result)
            assert live._draft_exit and Live.draft_round(live,{},"tactic")==8
            with (patch.object(flow,"observe_snapshot",side_effect=[dict(screen=invalid,round=displayed),snap]),
                  patch.object(draft,"_run") as run):
                try:
                    live.io_snapshot()
                    live.io_snapshot()
                    live.io_draft_encode("tactic")
                except RuntimeError as exc:
                    assert "衔接中断" in str(exc),exc
                else:
                    raise AssertionError("stale native round reached card selection")
                run.assert_not_called()
                assert live._draft_exit is None and live.state.clock_round==8 and not live.state.pending_action
                refused.append(dict(margin=margin,screen=invalid,round=displayed,native=8))

    class Passive(native.OfflineController):
        inputs=captures=0
        def screencap(self):
            self.captures+=1
            return self.image
        def refuse(self,*_):
            self.inputs+=1
            return False
        click=touch_down=touch_move=touch_up=swipe=press_key=refuse

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    source=ROOT/".runtime/trial10/joint034-9check.png"
    ctrl=Passive(decode_frame(source))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    res=Resource()
    assert res.use_cpu() and res.post_bundle(KIT/"resource").wait().succeeded
    port=Tasker()
    assert port.bind(res,ctrl)
    session=port.screen_recognizers=SessionRecognizers(res)
    desktop_recovery.install(lambda:None)
    actual=Worker(catalog.for_mode("mode_multi_funny"),8)
    actual.tasker=port
    actual.state.prep_expires_at-=30
    session.desktop_wait_owner=actual
    with patch.object(live_module,"TIMEOUT_MS",4000):
        actual.io_battle()
        actual.io_snapshot()
    session.desktop_wait_owner=None
    assert actual._observation.get("round") is None and actual._observation["screen"]=="tacticSelection"
    assert actual._draft_exit and actual.draft_round({},"tactic")==9
    assert actual.state.clock_round==9 and actual.state.round==8 and ctrl.inputs==0 and ctrl.captures>=2
    assert 0<actual.state._deadline-perf_counter()<=125
    print("PASS",len(rows),"synthetic exits, 1 archived tactic screen,",ctrl.captures,"captures, no input")
    if write:
        report=dict(offline=True,deviceInputs=0,liveMatch=False,rows=rows,refused=refused,version=APP.name,
                    fixture="Stub previous Ready proof, spent 30s in battle. Matrix uses scripted snapshots. "
                            "Final case reuses a static R9 tactic PNG for real WaitBattle and Observe. No submission.",
                    realFrame=dict(sha256=sha256(source.read_bytes()).hexdigest(),captures=ctrl.captures,
                                   observed=actual._observation,clockRound=actual.state.clock_round),
                    hashes={p:sha256((APP/"tools"/p).read_bytes()).hexdigest()
                            for p in ("desktop_recovery.py","desktop_draft.py")})
        out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment056"))/"review"
        out.mkdir(exist_ok=True, parents=True)
        name="draft-round-source.json" if APP==ROOT else "draft-round-bundle.json"
        (out/name).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    if sys.argv[1:] in (["--offline"],["--record"]):
        replay("--record" in sys.argv)
    else:
        unittest.main()
