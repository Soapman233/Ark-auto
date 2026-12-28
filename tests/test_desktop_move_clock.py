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
             post_delay=0., pc=False, rejected_hud=None, change=None, widen=False, duplicate=False):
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

    def check():
        nonlocal now,final_guard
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
        if image.unread:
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
            app.io_board_observation()
            try:
                app._desktop_decide()
            except PrepCutoff:
                decision = "cutoff"
            else:
                decision = app.command["name"]
    return dict(next=decision, sent=sent, decisions=app.preparation_view.call_count,
                deadline=round(app.state._deadline,4), savedDeadline=round(app.state.prep_expires_at-1000,4),
                now=round(now,4), saves=app.save.call_count, proof=p)


@unittest.skipUnless((KIT/"harness/live.py").is_file(), "Requires the local harness")
class MoveClock(unittest.TestCase):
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
