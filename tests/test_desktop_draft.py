"""Joint tactic verification on recorded images and an in-memory controller only."""
from pathlib import Path
import os
import json
import time
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"), str(KIT)]
import desktop_draft as draft


def _text(value, box):
    return NS(text=value, score=.99, box=box)


def _recorded(first, second, temp, *, scenario="normal"):
    """Run the installed Maa nodes out of process so their log handles close."""
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    os.environ.update(OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    os.chdir(KIT)
    from PIL import Image
    import numpy as np
    from harness.screen import capture
    from harness.screen.native import OfflineController, Frame
    from harness.screen.session import task_recognition, run
    from desktop_prep_link import PrepLink
    from harness.screen import live_bridge

    def image(path):
        with Image.open(path) as src:
            return np.asarray(src.convert("RGB").resize((1280, 720)))[:, :, ::-1].copy()

    class Recording(OfflineController):
        def touch_down(self, contact, x, y, pressure):
            self.touches.append((x, y))
            return True

        def touch_up(self, contact):
            return True

        def click(self, x, y):
            self.touches.append((x, y))
            return True

    ctl = Recording(image(first))
    ctl.touches = []
    assert ctl.set_screenshot_use_raw_size(True)
    assert ctl.post_connection().wait().succeeded
    offline = capture.session(controller=ctl, catalog=KIT/"engines/newsim-lifted/data/versions/act3autochess-v3_1_1",
                              log_dir=Path(temp))
    from harness import live as native
    from harness.adapters.alpha import AlphaBackend, AlphaPolicy
    from desktop_worker import DesktopLive

    class Replay(PrepLink, draft.JointDraftMixin, native.Live):
        multi_modes = native.MULTI_MODES
        _uncertain_attach_round = None
        prep_deadline = DesktopLive.prep_deadline

        def __init__(self):
            # Do not call Live.__init__, which would open a device. Restore
            # the recorded holdings and run just the local model sidecar.
            self.a = NS(multi=True)
            self.tasker, self.reader = offline.tasker, offline.reader
            self.guard = NS(check=lambda: None, pc=False)
            self.req, self.clock = {"mode":"joint"}, NS(pc=False)
            self.facts = {"screen": "tacticSelection", "multi":True}
            self.events, self.choice_source = native.Events(), None
            self.logs, self.saves = [], []
            self.log = lambda row: self.logs.append(dict(row, t=time.time()))
            self.save = lambda: self.saves.append((self.state.pending_action, self.state.round))
            self.doc = native.load_checkpoint(ROOT/"runs/desktop/joint034-live-01-d/live/alpha-ark/game00/state.json")
            self.state = native.GameState(**self.doc["state"])
            self.state.prep_expires_at = None  # The original wall-clock expiry is past.
            self.reader.mode_id_hint = self.state.mode_id
            self.slots = json.loads((KIT/"calib/slots.json").read_bytes())
            self.backend = AlphaBackend(AlphaPolicy(KIT/"models/alpha-ark/econ-v0.3.0"))

        def bind(self, sidecar):
            self.sc = sidecar
            squad = self.sc.request("squadCatalog", {}, names=self.backend.capabilities.squad_picks)
            self.squad_records, self.squad_loadouts = squad["records"], squad["picks"]
            self.gd = native.load(native.NEWSIM_CATALOG).with_squad(self.squad_records).for_mode(self.state.mode_id)
            self.track = native.Track(self.gd, legacy_equip_snapshot=False)
            assert native.restore_track(self.track, self.doc)
            self.backend.bind_engine(self.sc)

    live = Replay()

    class Observe:
        seen = False

        def analyze(self, context, args):
            frame = Frame(context, args.image)
            self.seen = frame.hit("Tactic.Screen") and not draft._turn(frame)
            assert draft._Check(live).inspect(frame, draft.READ) is None
            return (0, 0, 1, 1)

    observer = Observe()
    with task_recognition(live.tasker, "ArkNavigation", observer):
        name = "Test.ObserveOnly"
        result = run(live.tasker, name, {name:dict(recognition="Custom", custom_recognition="ArkNavigation",
                     custom_recognition_param=name, action="DoNothing", pre_delay=0, post_delay=0)})
    assert result.succeeded and observer.seen and not ctl.touches
    ctl.image = image(second)
    sidecar = native.Sidecar(str(KIT/"engines/newsim-lifted"), version=native.NEWSIM_VERSION,
                            **live.backend.engine_options)
    try:
        live.bind(sidecar)
        started = time.perf_counter()
        live.io_draft_encode("tactic")
        encoded = time.perf_counter()
        assert not ctl.touches
        if scenario == "delayed":
            time.sleep(5.2)
        try:
            with patch.object(draft, "_confirmations", lambda f, slot=None: [(5, (910, 613, 100, 30))] if ctl.touches else []):
                live.io_draft_submit("tactic", "Tactic.Select")
        except RuntimeError as exc:
            if scenario != "delayed" or not hasattr(draft, "tactic_clock"):
                raise
            assert "余时不足" in str(exc) and not ctl.touches and not live.logs
            return dict(error=str(exc), elapsedMs=round((time.perf_counter()-started)*1000), taps=[])
        completed = time.perf_counter()
    finally:
        sidecar.close()
        sidecar.p.wait(timeout=6)
        sidecar.p.stdin.close()
        sidecar.p.stdout.close()
    cards = live.model_state["match"]["sp"]["cards"]
    assert [c["id"] for c in cards] == ["allybuff_select_"+s for s in ("2_8", "6", "3", "4", "5", "1")]
    assert [c["idx"] for c in cards if not c["soldOut"]] == [2, 4, 5]
    assert live.row["alphaArk"]["count"] == 3
    assert live.command == {"name": "card", "slot": 5}
    assert live.model_state["match"]["round"] == 9
    assert live.logs[-1]["decision"] == "tactic draft"
    receipt = live.logs[-1]["result"]
    assert receipt["submitted"] and receipt["cardId"] == "allybuff_select_1"
    assert receipt["steps"] == [draft.SUBMIT, draft.PICK, draft.CONFIRM, "Draft.Submitted"]
    assert live.saves[-2][0]["action"] == "tactic" and live.saves[-1] == (None, 9)
    assert live.state.round == 9 and live._joint_tactic is None and live._joint_submitted == (0, 9)
    assert len(ctl.touches) == 2
    assert 940 <= ctl.touches[0][0] < 1145 and 420 <= ctl.touches[0][1] < 489
    assert 910 <= ctl.touches[1][0] <= 1010 and 613 <= ctl.touches[1][1] <= 643
    sample = dict(taps=ctl.touches, encodeMs=round((encoded-started)*1000,2),
                  elapsedMs=round((completed-started)*1000,2), submitMs=round((completed-encoded)*1000,2),
                  slot=live.command["slot"], decision=live.logs[-1])
    if not hasattr(draft,"tactic_clock"):
        return sample
    assert scenario!="delayed"
    proof = receipt["tacticTiming"]
    assert draft.tactic_clock.valid_clock(proof, live.state.mode_id, 9)
    assert [r["seconds"] for r in proof["checks"]] == [7]*3
    # No historical confirmation frame survived. The original prep screenshot
    # follows a simulated confirmation. Keep all subsequent recognition native.
    ctl.image = image(ROOT/".runtime/trial10/joint034-9mid.png")
    live.facts.update(start="current",hasCheckpoint=False,loop=False,multi=True,confirm=False,
                      previous="Draft.Next",sceneChanged=False,limit=False,collected=False,
                      fullScan=False,rewardKind=None,rewardEffect=None,screen="unknown")
    live.a.save_battle_layout = live.a.field_check = False
    assert live.tasker.screen_recognizers.resource.override_pipeline({"Prep.Read":dict(next=["Live.Yield"])})
    assert live_bridge.dispatch(live,"Live.Step",live.facts) == "Live.Yield"
    assert len(ctl.touches)==2 and live.logs[-1]["decision"]=="tactic handoff"
    assert live.logs[-1]["result"]["sourceCommandId"] == sample["decision"]["commandId"]
    assert live.logs[-1]["result"]["entrySeconds"] == 23 and live.logs[-1]["result"]["readSeconds"] == 23
    assert 0 < live.state._deadline-time.perf_counter() <= 23
    sample["handoff"]=live.logs[-1]
    # The transitions on either side of this action are synthetic, not round
    # evidence. Verify the actual Maa calls against the two replay records.
    from datetime import datetime
    from desktop_joint_audit import native_events, _tactic_chain
    import desktop_tactic_dispatch
    strict = hasattr(desktop_tactic_dispatch, "TacticReceipts")
    errors, events, bounds = set(), [], {}
    current = hasattr(desktop_tactic_dispatch, "_unambiguous")
    native_events(Path(temp),os.getpid(),datetime.now().astimezone().tzinfo,"adb",errors,tactics=events,
                  check_tactic_origin=True, **({"check_tactic_receipts": True} if strict else {}),
                  **({"tactic_bounds":bounds,"strict_tactics":True} if current else {}))
    assert not errors and len(events)==4,(errors,events)
    rows=[dict(t=events[0][0]-1,decision="starting battle",round=8),sample["decision"],sample["handoff"],
          dict(t=sample["handoff"]["t"]+1,decision="starting battle",round=9)]
    assert _tactic_chain(rows,events,live.state.mode_id,live.state.band_id,{live.state.stage_id},
                         require_dispatch=True, **({"strict":True,"bounds":bounds} if current else {})), (proof, events[2:])
    if current:
        from desktop_joint_audit import _tactic_times
        sample.update(tacticTimes=_tactic_times(rows), tacticBounds=bounds)
    sample.update(native=events,verifiedTacticChain=True,verifiedNativeReceipts=strict,syntheticRoundBoundaries=True)
    return sample


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.live = NS(reader=Mock(), state=NS(round=8, game=0, mode_id="mode_multi_funny", reconnecting=False),
                       guard=NS(check=Mock()))
        self.cards = [dict(idx=i, id=f"id{i}", soldOut=i in (0, 1, 3), kind="tactic") for i in range(6)]
        self.boxes = [(10+i, 22, 50, 18) for i in range(6)]
        self.expected = dict(signature=draft._signature(self.cards), slot=5, id="id5", priorRound=8,
                             round=9, game=0, mode="mode_multi_funny", origin=draft._origin(self.live))
        window = self.expected["window"] = draft.tactic_clock.Window()
        window.check(draft.READ, 10, time.perf_counter())
        self.timer = patch.object(draft.tactic_clock, "seconds", return_value=9)
        self.timer.start()
        self.addCleanup(self.timer.stop)
        self.check = draft._Check(self.live, self.expected)
        self.grid = patch.object(draft, "_grid", return_value=(self.cards, self.boxes))

    def test_requires_current_turn(self):
        frame = Mock()
        frame.hit.return_value = True
        frame.rows.return_value = [_text("当前轮到你决策", [0, 0, 2, 2])]
        self.assertTrue(draft._turn(frame))
        frame.rows.return_value[0].score = .60
        self.assertFalse(draft._turn(frame))
        frame.rows.return_value = [_text("队友正在决策", [0, 0, 2, 2])]
        self.assertFalse(draft._turn(frame))
        with patch.object(draft, "_grid", return_value=None):
            self.assertIsNone(self.check.inspect(frame, draft.PICK))
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))

    def test_initial_read_rejects_wrong_turn_before_scene(self):
        own = _text("当前轮到你决策", [0, 0, 2, 2])
        weak = NS(text=own.text, box=own.box, score=.899)
        for rows in ([], [weak], [own, own], [_text("队友正在决策", own.box)]):
            with self.subTest(rows=rows):
                frame = Mock()
                frame.rows.return_value = rows
                self.assertFalse(draft._turn(frame, reading=True))
                frame.rows.assert_called_once_with("Bounty.MultiTurn")
                frame.scene.assert_not_called()
                frame.hit.assert_not_called()

    def test_initial_read_requires_real_tactic_even_after_scene(self):
        for scene, hit in (("tacticSelection", True), ("tacticSelection", False), ("bountySelection", False)):
            with self.subTest(scene=scene, hit=hit):
                frame = Mock()
                frame.scene.return_value = scene
                frame.hit.return_value = hit
                frame.rows.return_value = [_text("当前轮到你决策", [0, 0, 2, 2])]
                self.assertIs(draft._turn(frame, reading=True), hit)
                self.assertEqual([m[0] for m in frame.mock_calls], ["rows", "scene", "hit"])
                frame.hit.assert_called_once_with("Tactic.Screen")

    def test_scene_prefetch_only_on_passive_initial_read(self):
        with patch.object(draft, "_turn", return_value=True) as turn, patch.object(draft, "_grid", return_value=None) as grid:
            for check, step, allowed in ((draft._Check(self.live), draft.READ, True),
                                         (self.check, draft.PICK, False),
                                         (self.check, draft.READ, False),
                                         (draft._Check(self.live), draft.PICK, False)):
                frame = object()
                self.assertIsNone(check.inspect(frame, step))
                turn.assert_called_with(frame, reading=allowed)
                grid.assert_called_with(frame, self.live.reader, check.window)
            self.check.picked = True
            self.live._tactic_attempt = (0, 9)
            with patch.object(draft, "_confirmations", return_value=[(5, (914, 617, 122, 23))]):
                self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            turn.assert_called_with(frame, reading=False)
            grid.assert_called_with(frame, self.live.reader, self.check.window)
        draft.tactic_clock.seconds.assert_not_called()

    def test_submission_checks_tactic_before_turn_and_never_primes_scene(self):
        frame = Mock()
        frame.hit.side_effect = [True, False]
        frame.rows.return_value = [_text("当前轮到你决策", [0, 0, 2, 2])]
        self.assertTrue(draft._turn(frame))
        self.assertFalse(draft._turn(frame))
        self.assertEqual([m[0] for m in frame.mock_calls], ["hit", "rows", "hit"])
        frame.scene.assert_not_called()

    def _solo_reader(self):
        class Reader:
            def tactic_offer(self, frame, slot):
                return frame.solo(slot)

            def read(self, frame):
                frame.observed(self)
                offers = [self.tactic_offer(frame, slot) for slot in range(3)]
                return dict(config=dict(modeId=frame.mode), match=dict(round=frame.rnd, sp=offers),
                            unread=["self.lp", "match.sp.cards"] + ([] if any(offers) else ["match.sp"]))

        module = NS(Reader=Reader, BOUNTY_SLOTS=("Left", "Center", "Right"))
        self.enterContext(patch.dict(sys.modules, {"harness.screen.read": module}))
        self.live.reader = Reader()
        return NS(scene=Mock(return_value="tacticSelection"), mode=self.live.state.mode_id,
                  rnd=9, observed=Mock(), solo=Mock(return_value="unrelated name")), module

    def test_read_only_the_verified_six_tactic_cards(self):
        frame, _ = self._solo_reader()
        check = draft._Check(self.live)
        with self.grid, patch.object(draft, "_turn", return_value=True), patch.object(draft, "_confirmations", return_value=[]):
            self.assertEqual(check.inspect(frame, draft.READ), (0, 0, 1, 1))
        self.assertEqual(check.state["match"], dict(round=9, spRound=True, sp=dict(cards=self.cards, taken=None)))
        self.assertEqual(check.state["config"]["modeId"], frame.mode)
        self.assertEqual(check.state["unread"], ["self.lp", "match.sp"])
        self.assertEqual(check.signature, draft._signature(self.cards))
        draft.tactic_clock.seconds.assert_called_once_with(frame)
        frame.solo.assert_not_called()
        self.assertIsNot(frame.observed.call_args.args[0], self.live.reader)
        self.assertEqual(self.live.reader.tactic_offer(frame, 1), "unrelated name")

    def test_grid_and_both_confirmation_rows_still_gate_the_read(self):
        frame, _ = self._solo_reader()
        for turn, grid, buttons in ((False, (self.cards, self.boxes), []), (True, None, []),
                                    (True, (self.cards, self.boxes), None),
                                    (True, (self.cards, self.boxes), [(2, self.boxes[2])])):
            with patch.object(draft, "_turn", return_value=turn), patch.object(draft, "_grid", return_value=grid), \
                    patch.object(draft, "_confirmations", return_value=buttons):
                check = draft._Check(self.live)
                self.assertIsNone(check.inspect(frame, draft.READ))
                self.assertIsNone(check.state)
        frame.observed.assert_not_called()
        draft.tactic_clock.seconds.assert_not_called()

    def test_nonstandard_reader_and_other_scenes_keep_original_read(self):
        frame, module = self._solo_reader()
        reader = self.live.reader
        for scene, slots in (("bountySelection", module.BOUNTY_SLOTS), ("tacticSelection", ("new",))):
            frame.scene.return_value = scene
            with patch.object(module, "BOUNTY_SLOTS", slots):
                draft._joint_read(reader, frame)
                self.assertIs(frame.observed.call_args.args[0], reader)
        self.assertEqual(frame.solo.call_count, 6)
        with patch.object(reader, "tactic_offer", return_value=None) as custom:
            draft._joint_read(reader, frame)
            self.assertEqual(custom.call_count, 3)
        with patch.object(reader, "read", return_value={"native": True}) as custom:
            self.assertEqual(draft._joint_read(reader, frame), {"native": True})
            custom.assert_called_once_with(frame)

    def test_no_shared_reader_changes_on_error_or_next_frame(self):
        frame, _ = self._solo_reader()
        reader = self.live.reader
        frame.observed.side_effect = RuntimeError("native read failed")
        with self.assertRaisesRegex(RuntimeError, "native read failed"):
            draft._joint_read(reader, frame)
        self.assertNotIn("tactic_offer", vars(reader))
        frame.observed.side_effect = None
        frame.rnd, frame.mode = 10, "mode_multi_abyss"
        state = draft._joint_read(reader, frame)
        self.assertEqual((state["match"]["round"], state["config"]["modeId"]), (10, frame.mode))
        self.assertIsNot(frame.observed.call_args_list[0].args[0], frame.observed.call_args.args[0])
        frame.solo.assert_not_called()

    def test_claimed_or_changed_card_and_round(self):
        with patch.object(draft, "_turn", return_value=True), self.grid, patch.object(draft, "_confirmations", return_value=[]):
            for slot in (0, 1, 3):
                self.expected.update(slot=slot, id=f"id{slot}")
                self.assertIsNone(self.check.inspect(None, draft.PICK))
            self.expected.update(slot=5, id="id5")
            self.live.state.round = 9
            self.assertIsNone(self.check.inspect(None, draft.PICK))
            self.live.state.round = 8
            self.cards[2]["soldOut"] = True
            self.assertIsNone(self.check.inspect(None, draft.PICK))
            self.cards[2]["soldOut"] = False
            self.cards[5]["id"] = "changed"
            self.assertIsNone(self.check.inspect(None, draft.PICK))

    def test_invalidated_origin_blocks_pick_and_confirmation(self):
        with patch.object(draft, "_turn", return_value=True), self.grid, patch.object(draft, "_confirmations", return_value=[]) as buttons:
            self.live.state.stage_id = "another_map"
            self.assertIsNone(self.check.inspect(None, draft.PICK))
            self.live.state.stage_id = None
            self.assertEqual(self.check.inspect(None, draft.PICK), self.boxes[5])
            buttons.return_value = [(5, (10, 20, 30, 40))]
            self.live._desktop_ready_epoch = 1
            self.assertIsNone(self.check.inspect(None, draft.CONFIRM))
            self.assertFalse(self.check.confirmed)

    def test_exact_confirmation_slot_after_our_own_selection(self):
        frame = Mock()
        slot5 = _text("确认选择", [914, 617, 122, 23])
        slot2 = _text("确认选择", [914, 315, 122, 23])
        with patch.object(draft, "_turn", return_value=True), self.grid:
            frame.rows.side_effect = [[], [slot5]]
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            frame.rows.side_effect = [[], [slot5]]
            self.assertIsNone(self.check.inspect(frame, draft.PICK))
            frame.rows.side_effect = [[], []]
            self.assertEqual(self.check.inspect(frame, draft.PICK), self.boxes[5])
            for buttons in ([[slot2], []], [[slot2], [slot5]], [[], []]):
                frame.rows.side_effect = lambda name, roi: buttons[0 if roi[1] == 307 else 1]
                self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            frame.rows.side_effect = lambda name, roi: [slot5] if roi[1] == 604 else []
            self.assertEqual(self.check.inspect(frame, draft.CONFIRM), tuple(slot5.box))
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))

    def _picked_prompt(self, slot=5):
        self.expected.update(slot=slot, id=f"id{slot}")
        self.check.picked = True
        self.live._tactic_attempt = (0, 9)
        self.check.window.check(draft.PICK, 9, time.perf_counter())
        rows = {307: [], 604: []}
        frame = Mock()
        frame.hit.return_value = True

        def recognize(name, *, roi=None):
            if name == "Bounty.MultiTurn":
                return [_text("当前轮到你决策", [0, 0, 2, 2])]
            self.assertEqual(name, "Bounty.MultiConfirm")
            self.assertEqual(roi, [170, roi[1], 980, 62])
            return rows[roi[1]]

        frame.rows.side_effect = recognize
        # Same six confirmation rectangles for public tests without a native kit.
        flow = NS(multi_confirm_roi=lambda i: [173 + 342*(i%3), 307 + 297*(i//3), 289, 62])
        self.enterContext(patch.dict(sys.modules, {"harness.screen.flow": flow}))
        return frame, rows

    def test_confirmation_missing_only_blocks_current_frame(self):
        frame, rows = self._picked_prompt()
        deadline = self.check.window.deadline
        with self.grid as grid:
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            self.assertEqual([m.kwargs["roi"][1] for m in frame.rows.call_args_list if m.kwargs], [604])
            grid.assert_not_called()
            draft.tactic_clock.seconds.assert_not_called()
            self.assertEqual(self.check.window.deadline, deadline)
            self.assertEqual(len(self.check.window.checks), 2)
            self.assertFalse(self.check.confirmed)
            frame.reset_mock()
            rows[604] = [_text("确认选择", [914, 617, 122, 23])]
            self.assertEqual(self.check.inspect(frame, draft.CONFIRM), (914, 617, 122, 23))
            self.assertEqual([m.kwargs["roi"][1] for m in frame.rows.call_args_list if m.kwargs], [604, 307])
            grid.assert_called_once_with(frame, self.live.reader, self.check.window)
            draft.tactic_clock.seconds.assert_called_once_with(frame)
            self.assertLessEqual(self.check.window.deadline, deadline)
            self.assertTrue(self.check.confirmed)
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))

    def test_confirmation_wrong_or_duplicate_prompt_never_reaches_grid(self):
        frame, rows = self._picked_prompt(2)
        own = _text("确认选择", [914, 315, 122, 23])
        wrong = _text("确认选择", [225, 315, 122, 23])
        weak = NS(text=own.text, score=.879, box=own.box)
        other = _text("确认选择", [914, 617, 122, 23])
        with self.grid as grid:
            for top, bottom, order in (([], [other], [307]), ([weak], [], [307]),
                                       ([wrong], [], [307]), ([own, own], [], [307]),
                                       ([own], [other], [307, 604])):
                with self.subTest(top=top, bottom=bottom):
                    frame.reset_mock()
                    rows[307], rows[604] = top, bottom
                    self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
                    self.assertEqual([m.kwargs["roi"][1] for m in frame.rows.call_args_list if m.kwargs], order)
                    self.assertFalse(self.check.confirmed)
            grid.assert_not_called()
            draft.tactic_clock.seconds.assert_not_called()
            rows[307], rows[604] = [own], []
            self.assertEqual(self.check.inspect(frame, draft.CONFIRM), tuple(own.box))
            grid.assert_called_once()

    def test_confirmation_requires_turn_attempt_and_unchanged_grid(self):
        frame, rows = self._picked_prompt()
        rows[604] = [_text("确认选择", [914, 617, 122, 23])]
        with self.grid as grid:
            frame.hit.return_value = False
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            frame.rows.assert_not_called()
            frame.hit.return_value = True
            for attempt in (None, (1, 9), (0, 8)):
                self.live._tactic_attempt = attempt
                self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            self.assertTrue(all(m.args == ("Bounty.MultiTurn",) for m in frame.rows.call_args_list))
            grid.assert_not_called()
            self.live._tactic_attempt = (0, 9)
            self.cards[5]["soldOut"] = True
            self.assertIsNone(self.check.inspect(frame, draft.CONFIRM))
            grid.assert_called_once()
            self.assertFalse(self.check.confirmed)
            draft.tactic_clock.seconds.assert_not_called()

    def test_confirmation_wait_keeps_guard_and_expired_clock(self):
        frame, rows = self._picked_prompt()
        with self.grid as grid:
            self.live.guard.check.side_effect = [None, RuntimeError("guard stop")]
            with self.assertRaisesRegex(RuntimeError, "guard stop"):
                self.check.inspect(frame, draft.CONFIRM)
            grid.assert_not_called()
            self.live.guard.check.side_effect = None
            rows[604] = [_text("确认选择", [914, 617, 122, 23])]
            deadline = self.check.window.deadline
            with patch.object(draft.tactic_clock, "perf_counter", return_value=deadline-2):
                with self.assertRaisesRegex(RuntimeError, "余时不足"):
                    self.check.inspect(frame, draft.CONFIRM)
            self.assertFalse(self.check.confirmed)
            self.assertEqual(len(self.check.window.checks), 2)
            self.assertEqual(self.check.window.deadline, deadline)

    def test_submit_once_and_no_resume_fallback(self):
        live = draft.JointDraftMixin()
        live.a, live.state = NS(multi=True), NS(game=0, round=8, mode_id="mode_multi_funny")
        live.command, live.facts = dict(name="card", slot=5), dict(screen="tacticSelection")
        live._joint_tactic = self.expected
        card = self.cards[5]
        fields = dict(slot=5, draft_card=card, expected_id="id5", expected_round=9, draft_entry="Tactic.Select")
        with patch.object(draft, "_run", return_value=NS(nodes=[], finished=lambda x: False)) as submit:
            with self.assertRaisesRegex(RuntimeError, "未确认"):
                live.flow("select-tactic", **fields)
            with self.assertRaisesRegex(RuntimeError, "参数变化"):
                live.flow("select-tactic", **fields)
            submit.assert_called_once()
        live._draft_binding = ("Tactic.Select", "select-tactic", 5, "id5", 9)
        live.io_phase_entry = Mock()
        live.io_draft_phase("Draft.MultiPhase")
        self.assertIsNone(live._draft_binding)
        self.assertEqual(live.io_phase_entry.call_args.args[1]["Draft.MultiPhase"]["next"],
                         ["Scene.Preparation", "Scene.LeftPreparation"])

    def test_no_submission_if_session_or_model_changed(self):
        fields = dict(slot=5, draft_card=self.cards[5], expected_id="id5", expected_round=9,
                      draft_entry="Tactic.Select")
        with patch.object(draft, "_run") as submit:
            for what in ("mode", "game", "command", "screen", "multi"):
                with self.subTest(what=what):
                    live = draft.JointDraftMixin()
                    live._joint_tactic = self.expected
                    live.a = NS(multi=what != "multi")
                    live.state = NS(game=int(what == "game"), round=8,
                                    mode_id="mode_single_18" if what == "mode" else "mode_multi_funny")
                    live.command = dict(name="card", slot=2 if what == "command" else 5)
                    live.facts = dict(screen="preparation" if what == "screen" else "tacticSelection")
                    with self.assertRaisesRegex(RuntimeError, "参数变化"):
                        live.flow("select-tactic", **fields)
                    self.assertIsNone(live._joint_tactic)
            submit.assert_not_called()

    def test_leave_solo_and_bounty_paths_unmodified(self):
        class Native:
            def io_draft_encode(self, kind):
                return kind

            def flow(self, action, **kwargs):
                return action

        class Live(draft.JointDraftMixin, Native):
            pass
        live = Live()
        live.a = NS(multi=False)
        self.assertEqual(live.io_draft_encode("tactic"), "tactic")
        self.assertEqual(live.flow("select-tactic"), "select-tactic")
        live.a.multi = True
        self.assertEqual(live.io_draft_encode("bounty"), "bounty")
        self.assertEqual(live.flow("select-bounty"), "select-bounty")

    def test_real_offline_frames_and_in_memory_controller(self):
        run = ROOT/"runs/desktop/joint034-live-01-d"
        first = next(run.rglob("*DeviceCache.png"), None)
        second = ROOT/".runtime/trial10/joint034-9check.png"
        if not first or not second.is_file() or not (run/"live/alpha-ark/game00/state.json").is_file():
            self.skipTest("joint tactic frames unavailable")
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([str(KIT/"runtime/python.exe"), "-I", "-B", "-X", "utf8", __file__,
                            "--recorded", str(first), str(second), temp], check=True, timeout=30)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--timing"]:
        from hashlib import sha256
        run_dir=ROOT/"runs/desktop/joint034-live-01-d"
        files = [next(run_dir.rglob("*DeviceCache.png")), ROOT/".runtime/trial10/joint034-9check.png",
                 ROOT/".runtime/trial10/joint034-9mid.png"]
        result=dict(offline=True, deviceInputs=0, verifiedLive=False, simulatedPrompt=True, scriptedTransitions=True,
                    files={p.name:sha256(p.read_bytes()).hexdigest() for p in files},
                    draftHash=sha256(Path(draft.__file__).read_bytes()).hexdigest())
        if hasattr(draft,"tactic_clock"):
            result["modules"]={name:sha256((APP/"tools"/name).read_bytes()).hexdigest() for name in
                   ("desktop_tactic_clock.py","desktop_tactic_dispatch.py","desktop_draft.py",
                    "desktop_ready_dispatch.py","desktop_prep_link.py","desktop_joint_audit.py")}
        for scenario in ("normal","delayed"):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                result[scenario]=_recorded(*files[:2],folder,scenario=scenario)
        out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment056"))/"tactics"
        out.mkdir(parents=True,exist_ok=True)
        label = "prior" if not hasattr(draft,"tactic_clock") else "source" if APP == ROOT else "bundle"
        (out/(label+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
        print("PASS",label,result["normal"]["elapsedMs"], result["delayed"]["taps"])
    elif sys.argv[1:2] == ["--recorded"]:
        _recorded(*sys.argv[2:])
    else:
        unittest.main()
