"""Replay historical reward receipts and inject stale frames. No controller or gameplay."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from functools import lru_cache
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"),str(KIT)]
sys.path.append(str(ROOT/"tools"))
from desktop_prep_link import PrepLink
from desktop_resolution import JointClock
from harness.core.execution import PrepCutoff
from harness.core.modes import MODE_BY_LABEL
from harness.live import GameState, load, NEWSIM_CATALOG
from harness.runtime.rewards import LiveRewardMixin
from harness.screen.read import Reader
from harness.screen.device.hud import read_json


@lru_cache(maxsize=2)
def config(mode):
    return load(NEWSIM_CATALOG).for_mode(mode)


def archive():
    out, sources = [], {}
    for n in (0, 2, 4):
        path = ROOT / f".runtime/ark-full/ArkHarness/logs/live/alpha-ark/game{n:02}/decisions.jsonl"
        raw = path.read_bytes()
        sources[f"game{n:02}"] = sha256(raw).hexdigest()
        for line in raw.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row["decision"] != "recruitment reward":
                continue
            # Reconstruct the observation prior to AlphaArk reward_view from
            # the original six-slot encoded state. Preserve sparse card indices.
            view = deepcopy(row["state"])
            shop = view["self"]["shop"]
            slots = shop["slots"] = shop["rewardOffer"]["slots"]
            shop["rewardOffer"] = {"slots":[c for c in slots if c]}
            out.append((row,view))
    assert len(out)==8
    return out, sources


class Screens(LiveRewardMixin):
    def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
        assert entry == "Screen.ReadPreparation"
        view, seconds = self.frames.pop(0)
        self.reads += 1
        mode = view["config"]["modeId"]
        label = next(k for k,v in MODE_BY_LABEL.items() if v == mode)
        frame = NS(scene=lambda:"preparation", text=lambda *a,**kw:str(seconds),
                   rows=lambda *a,**kw:[NS(text=label, score=1)], view=view)
        return self.reader.read(frame)


class Session(PrepLink, Screens):
    def __init__(self, case, device="pc", initial=False):
        row, view = case
        rnd = row["round"]
        self.state = GameState(game=7, round=rnd, clock_round=rnd, prep_round=None if initial else rnd,
                               mode_id=view["config"]["modeId"], stage_id=view["match"]["stageId"])
        self.state._deadline = perf_counter()+43
        self.req = dict(mode="joint",device=device)
        self.clock = object()
        self.guard = NS(check=Mock())
        self.gd = config(self.state.mode_id)
        self.a = NS(multi=True)
        self.tasker = None
        self.facts = dict(multi=True,previous="Prep.ShopNext",rewardVisible=True,
                          rewardPending=True,rewardKind=None,equipmentReward=False)
        self.reader = NS(read=lambda f:f.view, reward_kind_hint=None)
        self.reader.slots = read_json(KIT/"calib/slots.json")
        self.reader.shop_positions = lambda mode,level:Reader.shop_positions(self.reader,mode,level)
        self.frames, self.reads = [], 0
        self.chess_gain_areas = lambda key:("hand",)
        self.save, self.log, self.record_gain, self.note_track_gifts = Mock(), Mock(), Mock(return_value=True), Mock()

    def start_prep_timer(self, rnd, started, seconds):
        self.state._deadline = min(started+seconds, self.state._deadline)

    def prep_deadline(self):
        return self.state._deadline

    def submit(self, case, send, receipt=None):
        row, view = deepcopy(case)
        self.row = {k:v for k,v in row.items() if k!="result"}
        self.command = self.row["command"]
        self.action, self.model_state = self.row["actionId"],self.row["state"]
        self.observed, self.reward_slot = view,self.command["slot"]
        self.offer = view["self"]["shop"]["slots"][self.reward_slot]
        send.return_value = row["result"]["receipt"] if receipt is None else receipt
        return self.io_reward_submit("recruitment reward", False)

    def read_next(self,*frames):
        self.frames.extend(frames)
        return self.read_observation(entry="Screen.ReadPreparation")


def paid(view):
    copy = deepcopy(view)
    shop = copy["self"]["shop"]
    shop.update(rewardPhase=False,rewardOffer=None,rewardPending=False,slots=[
        dict(id="chess_char_1_14_a", kind="chess", price=2,sold=False)])
    return copy


class Chain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, cls.sources = archive()

    def setUp(self):
        source = patch("harness.screen.shop.pick_reward")
        self.send = source.start()
        self.addCleanup(source.stop)

    def test_original_picks_and_legitimate_chains(self):
        for case in self.cases:
            app = Session(case)
            self.assertEqual(app.submit(case,self.send),case[0]["result"]["receipt"])
            after = paid(case[1])
            self.assertIs(app.read_next((after,29)),after)
            self.assertEqual(app.reads,1)
        for i in (0,3,5):
            a,b = self.cases[i:i+2]
            app = Session(a)
            app.submit(a,self.send)
            self.assertIs(app.read_next((b[1],29)),b[1])
            app.submit(b,self.send)
            self.assertEqual(app.reads,1)
            self.assertEqual(app.log.call_count,2)
        self.assertEqual(self.send.call_count,14)

    def test_native_cutoff_after_save_and_receipt_after_cutoff(self):
        # Cross the actual GameState deadline between the two checks. An
        # already submitted receipt still needs its original bookkeeping.
        for device in ("adb", "pc"):
            for left in (2.999, 3.0, 3.001):
                with self.subTest(device=device, left=left), patch("harness.core.checkpoint.time") as time:
                    case = self.cases[0]
                    app = Session(case, device)
                    app.state._deadline = 100
                    time.perf_counter.return_value = 96.5
                    def save():
                        if app.state.pending_action:
                            time.perf_counter.return_value = 100-left
                    app.save.side_effect = save
                    def submit(*args, **kwargs):
                        time.perf_counter.return_value = 101
                        return case[0]["result"]["receipt"]
                    self.send.reset_mock()
                    self.send.side_effect = submit
                    if left <= 3:
                        with self.assertRaises(PrepCutoff):
                            app.submit(case, self.send)
                    else:
                        self.assertEqual(app.submit(case, self.send), case[0]["result"]["receipt"])
                    for operation in (self.send, app.log, app.record_gain, app.note_track_gifts):
                        self.assertEqual(operation.call_count, int(left > 3))
                    self.assertIsNone(app.state.pending_action)
                    self.assertFalse(app.state.dirty_areas)
                    self.assertEqual(app._joint_reward_chain["verified"], left > 3)

    def test_bound_after_save_and_unknown_attach_clock(self):
        case = self.cases[0]
        for change in ("unknown", "looser", "round", "slot", "stop"):
            with self.subTest(change=change):
                app = Session(case, initial=True)
                def save():
                    if app.state.pending_action:
                        if change == "unknown": app.prep_deadline = lambda: None
                        if change == "looser": app.state._deadline += 1
                        if change == "round": app.state.round += 1
                        if change == "slot": app.reward_slot += 1
                        if change == "stop": app.guard.check.side_effect = RuntimeError("stop")
                app.save.side_effect = save
                with self.assertRaises(RuntimeError):
                    app.submit(case, self.send)
                self.assertIsNone(app.state.pending_action)
                app.log.assert_not_called()
                app.record_gain.assert_not_called()
        app = Session(case, initial=True)
        app.prep_deadline = lambda: None
        with self.assertRaisesRegex(RuntimeError, "倒计时"):
            app.submit(case, self.send)
        app.save.assert_not_called()
        self.send.assert_not_called()

    def test_low_time_mandatory_offer_keeps_native_timing_sample(self):
        for index, left in ((0, 12.377), (5, 26.977)):
            case = self.cases[index]
            app = Session(case)
            app.clock = JointClock(pc=True)
            app.clock.reserve({"name":"buy"}, left+12.1, rnd=app.state.round, boss=index == 5)
            pending = app.clock._pending
            self.assertIsNotNone(pending)
            app.state._deadline = perf_counter()+left
            app.submit(case, self.send)
            self.assertIs(app.clock._pending, pending)
            app.log.assert_called_once()
        self.assertEqual(self.send.call_count, 2)

    def test_stale_page_passive_read_rechecks_deadline_after_guard(self):
        from desktop_reward import recheck_joint
        from desktop_prep_link import _identity
        case = self.cases[0]
        for left in (None, 5, 5.001):
            app = Session(case)
            app.submit(case, self.send)
            key = _identity(app)
            app.state._deadline = 120
            def intervene():
                if left is None:
                    app.prep_deadline = lambda: None
                else:
                    app.state._deadline = 100+left
            app.guard.check.side_effect = intervene
            with patch("desktop_reward.perf_counter", return_value=100):
                if left is None or left <= 5:
                    with self.assertRaises(RuntimeError):
                        recheck_joint(app, key, case[1], 20, None)
                else:
                    self.assertTrue(recheck_joint(app, key, case[1], 20, None))
            self.assertTrue(app._joint_reward_chain["verified"])
            app.record_gain.assert_called_once()
        self.assertEqual(self.send.call_count, 3)

    def test_one_passive_reread_for_stale_frames(self):
        for device in ("pc","adb"):
            for initial in (True,False):
                for after in (self.cases[1][1], paid(self.cases[0][1])):
                    a = self.cases[0]
                    app = Session(a,device,initial)
                    app.submit(a,self.send)
                    self.assertIs(app.read_next((a[1],29),(after,26)),after)
                    self.assertEqual(app.reads,2)
                    self.assertLessEqual(app.prep_deadline()-perf_counter(),26)
                    self.assertEqual(app.record_gain.call_count,1)
                    self.assertEqual(app.log.call_count,1)
                    self.assertIsNone(app._desktop_reward)
        self.assertEqual(self.send.call_count,8)

    def test_mixed_transition_does_not_clear_previous_free_offer(self):
        a = self.cases[0]
        for device in ("pc","adb"):
            for lingering in (False, True):
                app=Session(a,device)
                app.submit(a,self.send)
                mixed=paid(a[1])
                mixed["self"]["shop"]["slots"].extend(deepcopy(a[1]["self"]["shop"]["slots"]))
                clean=paid(a[1])
                if lingering:
                    with self.assertRaisesRegex(RuntimeError,"换页"):
                        app.read_next((mixed,29),(mixed,28))
                    self.assertTrue(app._joint_reward_chain["verified"])
                else:
                    self.assertIs(app.read_next((mixed,29),(clean,28)),clean)
                    self.assertIsNone(app._joint_reward_chain)
                self.assertEqual(app.reads,2)
                self.assertEqual(app.record_gain.call_count,1)
        self.assertEqual(self.send.call_count,4)

    def test_persistent_stale_and_partial_page_hold(self):
        a,b = self.cases[:2]
        partial = deepcopy(a[1])
        shop = partial["self"]["shop"]
        shop["slots"][2] = None
        shop["rewardOffer"]["slots"].pop(0)
        for view in (a[1],partial):
            app = Session(a)
            app.submit(a,self.send)
            with self.assertRaisesRegex(RuntimeError,"换页"):
                app.read_next((view,29),(view,28))
            self.assertEqual(app.reads,2)
            # Even another policy command ID on the same page cannot select.
            altered = deepcopy(a)
            altered[0]["commandId"] = b[0]["commandId"]
            with self.assertRaisesRegex(RuntimeError,"换页"):
                app.submit(altered,self.send)
            self.assertEqual(app.log.call_count,1)
        self.assertEqual(self.send.call_count,2)

    def test_stop_deadline_clock_jump_and_round_mismatch(self):
        a,b = self.cases[:2]
        for fault in ("stop","short","clock","round","mode","unread","stage"):
            with self.subTest(fault=fault):
                app = Session(a)
                app.submit(a,self.send)
                view = deepcopy(b[1])
                if fault=="round": view["match"]["round"] += 1
                if fault=="stage": view["match"]["stageId"]="changed"
                if fault=="mode": view["config"]["modeId"]="mode_multi_normal"
                if fault=="stop":
                    def cancel():
                        if app.reads: raise RuntimeError("stop")
                    app.guard.check.side_effect=cancel
                with self.assertRaises(RuntimeError):
                    app.read_next((a[1],5 if fault=="short" else 29),
                                  (view,30 if fault=="clock" else "" if fault=="unread" else 28))
                self.assertEqual(app.reads,1 if fault in ("short","stop") else 2)
                self.assertEqual(app.record_gain.call_count,1)
        self.assertEqual(self.send.call_count,7)

    def test_wrong_receipt_cannot_resume(self):
        a,b = self.cases[:2]
        for edit in (dict(slot=3),dict(price=True),dict(round=8),dict(id="wrong"),
                     dict(submitted=False),dict(shopLevel=1),dict(fundsBefore=7),dict(screenSlot=3)):
            app = Session(a)
            with self.assertRaisesRegex(RuntimeError,"回执"):
                app.submit(a,self.send,dict(a[0]["result"]["receipt"],**edit))
            with self.assertRaisesRegex(RuntimeError,"换页"):
                app.submit(b,self.send)
        self.assertEqual(self.send.call_count,8)

    def test_mumu_unconfirmed_selection_is_not_a_submission(self):
        from desktop_reward_trace import trace
        from harness.core.actions import ACT
        incident = trace()
        self.assertFalse(incident["submitted"])
        self.assertEqual(len(incident["rewardClicks"]),2)
        slot = incident["selected"]["slot"]
        row = dict(round=7,commandId="reconstructed",actionId=ACT["REWARD"]+slot,
                   command=incident["command"],state=incident["observed"],result=dict(receipt=None))
        case = (row,incident["observed"])
        app = Session(case,device="adb")
        self.send.side_effect = RuntimeError("unconfirmed")
        with self.assertRaisesRegex(RuntimeError,"unconfirmed"):
            app.submit(case,self.send)
        self.send.assert_called_once_with(None, app.reader, slot, expected_id=incident["selected"]["id"],
                                          expected_round=7, kind="chess")
        app.record_gain.assert_not_called()
        app.log.assert_not_called()
        self.assertFalse(app._joint_reward_chain["verified"])
        app.state.pending_action = None
        row["commandId"] = "second-request"
        with self.assertRaisesRegex(RuntimeError,"换页"):
            app.submit(case,self.send)
        self.assertEqual(self.send.call_count,1)


def record(prior):
    if not __debug__:
        raise RuntimeError("Assertions required")
    if prior:
        assert APP == ROOT/"dist/ArkAuto-Joint055-Alliance13-win-x64"
    cases, sources = archive()
    results = []
    def run(i, label, frames, next_case):
        first = cases[i]
        app = Session(first)
        with patch("harness.screen.shop.pick_reward") as send:
            error = None
            app.submit(first,send)
            try:
                observed = app.read_next(*frames)
                if observed is not frames[-1][0] or label == "persistent":
                    # A new policy invocation gets a fresh command ID even on
                    # the same stale page. Simulate an unchanged reward choice.
                    duplicate = deepcopy(first)
                    duplicate[0]["commandId"] = "new-observation"
                    app.submit(duplicate,send)
                elif next_case is not None:
                    app.submit(next_case,send)
            except RuntimeError as e:
                error = str(e)
            expected_error = not prior and label == "persistent"
            duplicate = label in ("persistent","toPaid") and prior
            expected_calls = 2 if next_case or duplicate else 1
            assert bool(error) == expected_error and (not error or "换页" in error)
            assert app.reads == (1 if prior or label=="nextOffer" else 2)
            assert send.call_count == expected_calls == app.record_gain.call_count
            picks = [call.kwargs["expected_id"] for call in send.call_args_list]
            assert picks[0] == first[0]["result"]["receipt"]["id"]
            if next_case:
                assert picks[-1] == next_case[0]["result"]["receipt"]["id"]
            results.append(dict(case=label, archivedIndex=i, round=first[0]["round"], reads=app.reads,
                                nativeCallsMocked=picks, duplicate=duplicate, stopped=bool(error)))
    for i,(_,view) in enumerate(cases):
        run(i,"persistent",[(view,29),(view,28)],None)
        run(i,"toPaid",[(view,29),(paid(view),28)],None)
    for i in (0,3,5):
        run(i,"nextOffer",[(cases[i+1][1],29)],cases[i+1])
    doc = dict(offline=True, deviceInputs=0, verifiedLive=False, prior=prior,
               notice="Encoded PC offers and stored receipts, simulated transitions and submissions.",
               sources=sources, archivedPicks=len(cases),
               modules={n:sha256((APP/"tools"/n).read_bytes()).hexdigest()
                        for n in ("desktop_prep_link.py","desktop_reward.py")},
               duplicates=sum(r["duplicate"] for r in results),
               stopped=sum(r["stopped"] for r in results), rows=results)
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment056"))/"reward"
    out.mkdir(exist_ok=True,parents=True)
    name = "prior" if prior else "source" if ROOT == APP else "bundle"
    (out/(name+".json")).write_text(json.dumps(doc,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print("PASS", name, "simulated reward paths", len(results), "duplicates", doc["duplicates"])


if __name__=="__main__":
    if sys.argv[1:] in (["--record"],["--prior"]):
        record(sys.argv[1:]==["--prior"])
    else:
        unittest.main()
