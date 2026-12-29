"""In-memory deployment callbacks and the real next decision clock. No device."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_move_guard as guard


def simulate(*, before=52, after=2, left=53, drag=1.8, guard_delay=0., read=.099,
             post_delay=0., pc=False, rejected_hud=None, change=None, widen=False, duplicate=False,
             partial=None, first_hud=23, gap=.6, fault=None):
    """Overlay only the clock and identity on a synthetic normal deployment."""
    import desktop_clock
    import desktop_worker as worker
    from harness import live
    from harness.core import checkpoint
    from harness.core.execution import PrepCutoff
    from harness.screen import native, deploy

    class Session(worker.DesktopLive, live.Live):
        def decide(self, st, kind):
            self.command = {"name":"refresh"}
            return 1, dict(action="refresh", command=self.command, round=1, decision=kind)

    now = 100.
    clock = NS(perf_counter=lambda:now, time=lambda:now+1000)
    p = dict(round=1, modeId="mode_multi_funny", stage="act3autochess_m01", sourceIndex=9, uid=11,
             id="chess_char_2_01_a", count=1, cap=8, row=9, col=6, dir="RIGHT", guarded=False, gesture=False)
    app = object.__new__(Session)
    app.state = live.GameState(game=0, round=1, clock_round=1, prep_round=1, mode_id=p["modeId"],
                               stage_id=p["stage"], prep_expires_at=now+1000+left, holdings_round=1)
    app.state._deadline = now + left
    app._prep_timer = ((0,1),now-5)
    app.gd = NS(mode={"rounds":{"1":{"prepTime":65}}},boss_round=14,hidden_round=15)
    app.reader = NS(mode_id_hint=p["modeId"])
    app.track = NS(deployed_chess_count=lambda:2)
    app.req = dict(mode="joint", device="pc" if pc else "adb")
    app.clock = worker.JointClock(pc=pc)
    app.row = dict(commandId="a"*32,moveProof=p)
    app.command = dict(name="move", uid=11, to=dict(area="board",row=9,col=6), dir="RIGHT")
    app.row["reserveSec"] = app.clock.reserve(app.command,left,rnd=1,boss=False,
        view={"self":{"hand":[dict(uid=11,kind="chess")],"board":[]}})
    app.observed = app.model_state = dict(config=dict(modeId=p["modeId"]), match=dict(round=1), self=dict(canReady=True))
    app.preparation_view = Mock(return_value=app.model_state)
    app.save = Mock()
    app.facts, app._shop_open, app.a = {}, False, NS(multi=True)
    app.sc = object()
    nav = NS(analyze=Mock(), AnalyzeResult=lambda box, detail:detail)
    app.tasker = NS(screen_recognizers=NS(_recognizers={"ArkDeploy":NS(active=nav)},pending_facing=None))
    sent = 0
    final_guard = False
    post_reads = []
    if partial:
        piece = NS(kind="chess", uid=11, id=p["id"])
        app.track = NS(deployed_chess_count=lambda:1, board={},
                       _loc_by_uid=lambda uid:dict(piece=piece,area="hand",idx=9))
        app.model_state["match"].update(stageId=p["stage"])
        app.model_state["self"].update(deployField="normal", deployTiles=["9,6"], board=[],
             deployCount=1, deployCap=8, hand=[None]*9+[vars(piece)])
        app.facts["command"]="move"
        app.state.pending_action = dict(action="layout",round=1,areas=["hand","board"])

    def check():
        nonlocal now,final_guard
        if fault=="stop" and post_reads:
            raise RuntimeError("stopped")
        if final_guard:
            now += guard_delay
            if widen:
                app.state._deadline += 30
            final_guard = False
    app.guard = NS(check=check)

    def tile(live, image, proof):
        nonlocal now,final_guard
        if image.pre:
            final_guard = True
            return "empty"
        if image.unread:
            return {"target":None,"both":None,"conflict":"another"}.get(partial, p["id"])
        if fault=="mismatch":
            return "another"
        now += read
        return p["id"]

    def frame(pre, seconds, unread=False):
        image = NS(pre=pre,unread=unread)
        texts = {"Round.Number":"回合1", "Screen.PrepSeconds":str(seconds),
                 "Screen.DeployCollapsed":"7" if pre else "6"}
        return NS(image=image, hit=lambda name:name=="Scene.BoardVisible", text=lambda name,**kw:texts[name],
                  rows=lambda *a,**kw:[NS(text="标准模拟",score=1.)])

    def task(tasker, entry, override):
        nonlocal now,sent
        pre = entry=="Board.Deploy"
        def analyze(seconds,unread=False):
            args = NS(custom_recognition_param=json.dumps(guard.BEFORE if pre else guard.AFTER),
                      image=frame(pre,seconds,unread))
            return nav.analyze(None,args)
        if pre and rejected_hud is not None:
            assert not analyze(rejected_hud, True)
            now += .1
        if not pre:
            spec = override[entry]
            assert entry==guard.AFTER_NODE and spec["action"]=="DoNothing" and spec["next"]==[]
            post_reads.append(spec["timeout"])
            if partial and len(post_reads)==1:
                assert not analyze(first_hud, True)
                now += gap
                if fault=="game": app.state.game += 1
                if fault=="command": app.row["commandId"]="b"*32
                if fault=="piece": app.track._loc_by_uid(11)["piece"].uid += 1
                if fault=="pending": app.state.pending_action = None
                if fault=="deadline": app.state._deadline = now + 2
                if fault=="holdings": app.state.holdings_round = 0
                if fault=="repeat": assert not analyze(first_hud, True)
                node = NS(name="", node_id=12, completed=False,action=None, recognition=None)
                if fault=="action": node.action=NS(success=False)
                if fault=="recognition": node.recognition=7
                return NS(succeeded=False,names=[],nodes=[] if fault=="missing" else [node],
                          finished=lambda node:False)
        passed = bool(analyze(before if pre else after))
        if pre and passed:
            sent += 1
            now += drag
        if not pre:
            if duplicate:
                assert analyze(after) is None
            now += post_delay
            if change:
                setattr(app.state, change, getattr(app.state,change)+1)
        return NS(succeeded=passed,names=[],nodes=[],finished=lambda node:passed)

    def source(reader,image,slot):
        if image.unread and (image.pre or partial!="target"):
            return None
        return dict(status="occupied" if image.pre else "empty", screenSlot=slot,id=p["id"])

    with (patch.object(guard,"perf_counter",clock.perf_counter),
          patch.object(checkpoint,"time",clock),patch.object(desktop_clock,"time",clock),
          patch.object(guard,"_geometry"),patch.object(guard,"_gesture",return_value=True),
          patch.object(native,"Frame",lambda context,image:image),patch.object(deploy,"PC",pc),
          patch("desktop_bench.source_slot",source),patch.object(guard,"_tile",tile)):
        try:
            guard._run(task,app.tasker,"Board.Deploy",{"Board.PickHand":{}},app,p)
        except RuntimeError as error:
            decision = type(error).__name__
        else:
            app.state.pending_action = None
            app.track.deployed_chess_count=lambda:2
            app.io_board_observation()
            try:
                app._desktop_decide()
            except PrepCutoff:
                decision = "cutoff"
            else:
                decision = app.command["name"]
    return dict(next=decision, sent=sent, decisions=app.preparation_view.call_count,
                postReads=post_reads,
                deadline=round(app.state._deadline,4), savedDeadline=round(app.state.prep_expires_at-1000,4),
                now=round(now,4), saves=app.save.call_count, proof=p)


@unittest.skipUnless((KIT/"harness/live.py").is_file(), "Requires the local harness")
class MoveClock(unittest.TestCase):
    def test_single_partial_post_frame_can_only_trigger_one_passive_review(self):
        for partial in ("source","target"):
            for pc in (False, True):
                with self.subTest(partial=partial, pc=pc):
                    result = simulate(partial=partial,pc=pc,after=23)
                    self.assertEqual(result["next"],"refresh")
                    self.assertEqual((result["sent"],result["postReads"]),(1,[500,1]))
                    self.assertEqual(result["proof"]["observedAfterCount"],2)
                    self.assertEqual(result["proof"]["postflightReview"],
                                     dict(firstHudSec=23,gapMs=600,reason=partial+"_unresolved"))
                    self.assertEqual(result["deadline"],124.8)
                    self.assertEqual(result["savedDeadline"],124.8)

    def test_review_demands_exactly_one_blank_terminal_and_same_pending_command(self):
        for partial, fault in ([("both",None), ("conflict",None)] +
                [("source",f) for f in ("stop","game","command","piece","pending","deadline",
                                       "holdings","repeat","action","recognition","missing")]):
            with self.subTest(partial=partial, fault=fault):
                result = simulate(partial=partial,fault=fault,after=23)
                self.assertEqual((result["next"],result["sent"],result["postReads"],result["decisions"]),
                                 ("RuntimeError",1,[500],0))
                self.assertNotIn("observedAfterCount",result["proof"])

    def test_review_rejects_stale_or_conflicting_evidence_without_any_more_input(self):
        for options, posts in [(dict(first_hud=17),1), (dict(gap=2.1),1), (dict(left=19),1),
                               (dict(gap=0.),2), (dict(post_delay=3.),2), (dict(change="game"),2),
                               (dict(after=24),2), (dict(after=20),2), (dict(read=3.),2),
                               (dict(fault="mismatch"),2), (dict(duplicate=True),2)]:
            with self.subTest(options=options):
                result = simulate(partial="source",**{"after":23,**options})
                self.assertEqual((result["next"],result["sent"],len(result["postReads"]),result["decisions"]),
                                 ("RuntimeError",1,posts,0))

    def test_low_after_countdown_reaches_native_cutoff_before_prediction(self):
        for pc in (False,True):
            result = simulate(pc=pc)
            self.assertEqual(result["next"],"cutoff")
            self.assertEqual((result["sent"],result["decisions"]),(1,0))
            self.assertEqual(result["deadline"],103.8)
            self.assertEqual(result["savedDeadline"],103.8)
            self.assertEqual(result["proof"]["observedAfterCount"],2)

    def test_postflight_and_callback_time_are_not_refunded(self):
        self.assertEqual(simulate(after=19,read=.5,post_delay=2.)["next"],"ready")
        self.assertEqual(simulate(after=8,post_delay=6.)["next"],"cutoff")
        result = simulate(after=8,post_delay=9.)
        self.assertEqual(result["deadline"],109.8)
        self.assertEqual(result["next"],"cutoff")

    def test_frozen_digits_or_a_longer_post_hud_cannot_extend_the_clock(self):
        result = simulate(before=20,after=20,drag=5)
        self.assertEqual(result["deadline"],120)
        self.assertEqual(result["next"],"ready")
        result = simulate(before=52,after=51,left=20)
        self.assertEqual((result["deadline"],result["saves"]),(120,0))
        self.assertEqual(simulate(after=53)["next"],"RuntimeError")
        self.assertEqual(simulate(after=48)["next"],"refresh")

    def test_before_guard_delay_and_unread_source_cannot_revive_the_drag(self):
        for args in (dict(before=17,guard_delay=.5),dict(before=18,pc=True,guard_delay=1),
                     dict(rejected_hud=7,before=52),dict(left=17,guard_delay=.5,widen=True)):
            with self.subTest(args=args):
                result = simulate(**args)
                self.assertEqual(result["sent"],0)
                self.assertFalse(result["proof"]["guarded"])
        self.assertEqual(simulate(before=17,guard_delay=.49,after=15)["sent"],1)

    def test_duplicate_positive_post_fails_before_a_second_decision(self):
        result = simulate(duplicate=True)
        self.assertEqual((result["next"],result["sent"],result["decisions"]),("RuntimeError",1,0))

    def test_new_round_or_new_game_cannot_inherit_an_old_read(self):
        for key in ("round","game","clock_round"):
            result = simulate(change=key)
            self.assertEqual((result["deadline"],result["saves"]),(153,0))
            self.assertEqual(result["next"],"RuntimeError")


if __name__ == "__main__":
    unittest.main()
