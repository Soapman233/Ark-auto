"""MuMu standard joint supply must never reach the native three-slot commands.

Only --replay loads the local ArkHarness, archived frames and Maa data router.
"""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP / "tools"))
import desktop_fastview as fast
import desktop_supply as supply
from desktop_draft import JointDraftMixin


MODE = "mode_multi_funny"
EMPTY = dict(match={"round": None}, config={"modeId": MODE}, equipmentOffers=[])
PARTIAL = dict(EMPTY, equipmentOffers=[dict(idx=0, id="fixture", name="fixture", tier=3, kind=None)])


class Fixture:
    def __init__(self):
        self.a = NS(multi=True)
        self.guard = NS(pc=False, check=lambda: None)
        self.req = dict(device="adb", mode="joint", token="127.0.0.1:16384", start="jointBriefing")
        self.facts = dict(start="current", multi=True, screen="equipmentSelection")
        self.state = NS(game=0, mode_id=MODE, stage_id="act3autochess_m01", round=2, pending_action=None,
                        reconnecting=False, holdings_round=2, preview_round=2, check_prep_time=lambda *_: None)
        self.rows, self.native = [], []
        self.log = self.rows.append
        self.attempts = 0


class Recorder:
    """A terminal port. Even the old submission path can only record a request."""
    def flow(self, action, **kwargs):
        self.attempts += 1
        self.native.append(action)
        return dict(round=kwargs.get("expected_round"))

    def io_supply_encode(self):
        self.native.append("encode")

    def io_supply_submit(self, entry):
        self.native.append(entry)

    def io_draft_phase(self, entry):
        self.native.append(entry)


class Port(Fixture, JointDraftMixin, supply.JointSupply, fast.FastView, Recorder):
    pass


class SupplyRouteTests(unittest.TestCase):
    def test_ambiguous_or_partial_read_never_uses_three_slots(self):
        for result in ({}, {"state": EMPTY}, {"state": PARTIAL, "peerSupply": None}):
            with self.subTest(result=result), patch.object(fast, "_supply_frame", return_value=result) as read:
                live = Port()
                with self.assertRaisesRegex(RuntimeError, "^道具补给"):
                    live.io_supply_encode()
                read.assert_called_once_with(live)
                self.assertEqual(live.native, [])
                self.assertFalse(any(row["decision"] == "supply observed" for row in live.rows))

    def test_direct_submission_and_resume_cannot_reach_native_targets(self):
        for action in ("submit", "flow", "resume"):
            with self.subTest(action=action):
                live = Port()
                with self.assertRaises(RuntimeError):
                    if action == "submit":
                        live.io_supply_submit("Supply.Submit")
                    elif action == "flow":
                        live.flow("select-equipment", draft_entry="Supply.Submit", slot=0)
                    else:
                        live.facts["previous"] = "Draft.Next"
                        live._draft_binding = ("Supply.Submit", "select-equipment", 0, "fixture", 3)
                        live.io_draft_phase("Draft.MultiPhase")
                self.assertEqual(live.native, [])
                self.assertEqual(live.attempts, 0)

    def test_conflicting_mode_or_stale_round_never_downgrades_to_solo(self):
        for adjust in (lambda p: setattr(p.a, "multi", False),
                       lambda p: p.facts.update(multi=False),
                       lambda p: p.req.update(modeId="mode_multi_normal"),
                       lambda p: setattr(p.state, "mode_id", None),
                       lambda p: setattr(p.state, "round", 0),
                       lambda p: setattr(p.state, "reconnecting", True),
                       lambda p: setattr(p.state, "pending_action", {"action": "supply"})):
            with self.subTest(adjust=adjust), patch.object(fast, "_supply_frame") as read:
                live = Port()
                adjust(live)
                with self.assertRaisesRegex(RuntimeError, "^道具补给"):
                    live.io_supply_encode()
                read.assert_not_called()
                self.assertEqual(live.native, [])

    def test_stop_during_scan_takes_precedence_over_ocr_error(self):
        live = Port()
        with patch.object(live.guard, "check", side_effect=[None, RuntimeError("stop")]), \
                patch.object(fast, "_supply_frame", side_effect=ValueError("OCR")):
            with self.assertRaisesRegex(RuntimeError, "^stop$"):
                live.io_supply_encode()
        self.assertFalse(live.native or live.rows)

    def test_known_nonstandard_modes_keep_their_original_encoder(self):
        for mode in ("mode_multi_normal", "mode_multi_hard", "mode_multi_abyss"):
            with self.subTest(mode=mode), patch.object(fast, "_supply_frame") as read:
                live = Port()
                live.req.update(modeId=mode, start="attach")
                live.state.mode_id = mode
                live.io_supply_encode()
                read.assert_not_called()
                self.assertEqual(live.native, ["encode"])

    def test_solo_supply_and_unrelated_commands_still_reach_native_port(self):
        live = Port()
        live.a.multi = live.facts["multi"] = False
        live.req["mode"] = "solo"
        live.state.mode_id = "mode_single_20"
        live.io_supply_encode()
        live.io_supply_submit("Supply.Select")
        live.flow("select-equipment")
        self.assertEqual(live.native, ["encode", "Supply.Select", "select-equipment"])
        live = Port()
        live._draft_binding = ("Bounty.MultiSelect", "select-bounty", 0, "fixture", 3)
        live.io_draft_phase("Draft.MultiPhase")
        live.flow("select-bounty")
        self.assertEqual(live.native, ["Draft.MultiPhase", "select-bounty"])


def replay():
    if not __debug__ or any(Path(m.__file__).resolve().parent != APP / "tools" for m in (fast, supply)):
        raise RuntimeError("Run the requested desktop replay with assertions enabled")
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT / "runs/desktop/assessment062")).resolve() / "supply-route"
    sys.path.insert(0, str(KIT))
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    from desktop_probe import decode_frame
    from harness.runtime.opening import LiveOpeningMixin
    from harness.screen.device.hud import read_json
    from harness.screen.live_bridge import dispatch
    from harness.screen.native import OfflineController
    from harness.screen.read import CATALOG, Reader, read_screen
    from harness.screen.session import SessionRecognizers
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    class Passive(OfflineController):
        inputs = 0

        def refuse(self, *_):
            self.inputs += 1
            return False

        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    class NativePort(LiveOpeningMixin, Recorder):
        # A native fallback would have submitted either the first non-empty
        # three-slot read or the non-empty retry directly in 0.6.1.
        def read(self):
            return self.read_observation()

        def read_observation(self, **kwargs):
            self.native.append("three-slot read")
            if self.first is None:
                return read_screen(self.tasker, self.reader, entry=kwargs["entry"])
            return deepcopy(self.first)

        def start_prep_timer(self, *args): pass
        def apply_round_promotions(self, *args): pass
        def screen_state(self, state): return state
        def save(self): pass
        def mark_holdings_dirty(self, *args): pass

        def decide(self, state, kind):
            self.native.append("model")
            self.command = dict(name="card", slot=0)
            return {}, {}

    class Live(Fixture, JointDraftMixin, supply.JointSupply, fast.FastView, NativePort):
        pass

    trial = ROOT / ".runtime/trial10"
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    controller = Passive(decode_frame(trial / "joint034-r3.png"))
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    resources = Resource()
    assert resources.use_cpu() and resources.post_bundle(KIT / "resource").wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resources, controller)
    tasker.screen_recognizers = SessionRecognizers(resources)
    reader = Reader(CATALOG, read_json(KIT / "calib/slots.json"))
    reader.mode_id_hint, reader.stage_hint = MODE, "act3autochess_m01"
    cases = []

    def exercise(name, first, override=None, expected=None):
        live = Live()
        live.tasker, live.reader, live.first = tasker, reader, first
        live.backend = NS(capabilities=NS(supply="model"))
        read = {"wraps": fast._supply_frame} if override is None else {"return_value": override}
        with patch.object(fast, "_supply_frame", **read) as scan:
            try:
                terminal = dispatch(live, "Live.Supply", live.facts)
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError((name, terminal, live.native))
            assert message.startswith("道具补给"), (name, message)
            scan.assert_called_once_with(live)
        assert not live.native and live.attempts == 0 and live.state.pending_action is None
        observations = [row["result"] for row in live.rows if row["decision"] == "supply observed"]
        if expected is None:
            assert not observations
        else:
            assert len(observations) == 1 and observations[0]["canClick"] is False
            assert (observations[0]["seconds"], observations[0]["occupied"]) == expected
        cases.append(dict(name=name, message=message, observations=observations, attempts=live.attempts))

    # Run the historical defect first so the old bundle fails at the unsafe
    # three-column route, rather than at a subsequent diagnostic assertion.
    exercise("fixture-nonempty-first", PARTIAL, {"state": EMPTY})
    exercise("fixture-nonempty-retry", EMPTY, {"state": PARTIAL, "peerSupply": None})
    exercise("fixture-empty", EMPTY, {})
    for key, expected in (("r3", (20, [])), ("pick", (15, [0, 3]))):
        controller.image = decode_frame(trial / f"joint034-{key}.png")
        exercise("history-" + key, None, expected=expected)
    assert controller.inputs == 0
    report = dict(offline=True, verifiedLive=False, attempts=sum(c["attempts"] for c in cases),
                  deviceInputs=controller.inputs, cases=cases)
    out.mkdir(parents=True, exist_ok=True)
    label = "source" if APP == ROOT else "bundle"
    (out / (label + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print("PASS", label, "MuMu joint supply", len(cases), "routes, zero submissions")


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        unittest.main()
