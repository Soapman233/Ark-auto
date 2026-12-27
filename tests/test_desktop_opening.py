"""Joint draft safety tests. --frames additionally replays the local MuMu captures."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_opening as opening
from desktop_briefing import STANDARD


def sample():
    return NS(req=dict(start="jointBriefing", device="adb", mode="joint", token="127.0.0.1:16384",
                       style="leithanien", allowPivot=False, preferReward=False, boardEvidence=False),
              state=NS(pending_opening={"modeId": STANDARD}, mode_id=STANDARD, band_id=None, round=None),
              facts=dict(start="current", multi=True, noMode=False, noBand=True,
                         jointOpening=True, phaseNode="Multi.StrategyTurn"),
              guard=NS(check=Mock(), pc=False), gd=NS(mode_id=STANDARD))


class JointDraftTests(unittest.TestCase):
    def test_legacy_court_cannot_arm_standard_opening(self):
        live = sample()
        live.req["style"] = "court"
        with self.assertRaisesRegex(ValueError, "灵巧"):
            opening.joint_commander(live)
        self.assertFalse(getattr(live, "_joint_commander_attempted", False))

    def test_only_confirmed_joint_opening(self):
        opening._check(sample())
        for field, changes in (
                ("req", dict(start="attach", device="pc", token="127.0.0.1:16416", mode="solo")),
                ("facts", dict(start="attach", multi=False, noMode=True, noBand=False,
                               jointOpening=False, phaseNode="Lifecycle.Squad")),
                ("state", dict(mode_id="mode_single_20", round=1, band_id="band_amiya",
                               pending_opening=None)), ("gd", {"mode_id": "other"})):
            for key, value in changes.items():
                with self.subTest(field=field, key=key), self.assertRaises(ValueError):
                    live = sample()
                    obj = getattr(live, field)
                    if isinstance(obj, dict):
                        obj[key] = value
                    else:
                        setattr(obj, key, value)
                    opening.joint_commander(live)

    def test_no_retry_or_stop_bypass(self):
        live = sample()
        live._joint_commander_attempted = True
        with self.assertRaisesRegex(ValueError, "不重复"):
            opening.joint_commander(live)
        live.guard.check.side_effect = RuntimeError("stopped")
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            opening.joint_commander(live)

    def test_only_passive_available_first_row(self):
        gd = Mock()
        gd.band.side_effect = lambda key: dict(name=key, skills=[dict(
            type="ACTIVE" if key == "band_sarkazb" else "PASSIVE")])
        gd.band_allowed.side_effect = lambda key: key != "band_emperor"
        commander = Mock()
        commander.available_portraits.return_value = {"band_amiya", "band_sarkazb", "band_emperor"}
        result = list(opening._candidates(gd, commander))
        self.assertEqual([item[0] for item in result], ["band_amiya"])

    def test_preference_ranks_existing_passive_cards_only(self):
        gd = Mock()
        gd.band.side_effect = lambda key: dict(name=key, skills=[dict(type="PASSIVE")],
                                               modeTypeList=["SINGLE"] if key == "band_sarkazb" else None)
        gd.band_allowed.return_value = True
        commander = Mock()
        commander.available_portraits.side_effect = lambda names: set(names)
        commander.card_template.side_effect = lambda name: name
        preferred = "band_emperor"
        candidates = tuple(opening._candidates(gd, commander, preferred))
        self.assertEqual([c[0] for c in candidates], ["band_emperor", "band_amiya", "band_qalaisa"])
        frame = Mock()
        frame.node.return_value = NS(hit=True, best_result=NS(box=(958, 206, 80, 80)))
        frame.hit.side_effect = [True, False]
        self.assertEqual(opening._portrait(frame, candidates)[0], preferred)
        self.assertIsNone(opening._fallback(gd, preferred, preferred, candidates))
        frame.hit.side_effect = [True, True, False]
        actual = opening._portrait(frame, candidates)[0]
        self.assertEqual(actual, "band_amiya")
        self.assertIn("未能确认", opening._fallback(gd, preferred, actual, candidates))
        self.assertIn("模式", opening._fallback(gd, "band_sarkazb", actual, candidates))
        self.assertIn("首行", opening._fallback(gd, "band_jesica", actual, candidates))
        self.assertEqual([r[0] for r in opening._candidates(gd, commander, "band_jesica")],
                         ["band_amiya", "band_emperor", "band_qalaisa"])
        # A partially visible portrait near the bottom lacks a complete taken label.
        frame.node.return_value = NS(hit=True, best_result=NS(box=(678, 626, 80, 80)))
        frame.hit.side_effect = [True]
        self.assertIsNone(opening._portrait(frame, candidates))

    def test_both_mode_crops_required(self):
        frame = Mock()
        for labels in (["入门协议"], [""], ["标准模拟", "入门协议"], ["标准模拟", ""]):
            frame.text.side_effect = labels
            self.assertFalse(opening._standard_frame(frame))
        frame.text.side_effect = ["标准模拟", "标准模拟"]
        self.assertTrue(opening._standard_frame(frame))

    def test_taken_or_unrecognized_card_not_tapped(self):
        candidates = [("a", "A", "first"), ("b", "B", "second")]
        frame = Mock()
        frame.node.return_value = NS(hit=True, best_result=NS(box=(818, 206, 80, 80)))
        frame.hit.side_effect = [True, True, False]
        self.assertEqual(opening._portrait(frame, candidates), ("b", "B", (858, 246, 1, 1)))
        frame.hit.side_effect = [True, True, True]
        self.assertIsNone(opening._portrait(frame, candidates))
        frame.hit.side_effect = [False]
        self.assertIsNone(opening._portrait(frame, candidates))

    def test_exact_preview_and_local_turn_required(self):
        frame = Mock()
        button = NS(text="确认选择", score=.99, box=[1050, 644, 106, 31])
        frame.rows.return_value = [button]
        frame.text.return_value = "阿米娅"
        frame.hit.side_effect = [True, False]
        self.assertIsNone(opening._confirm(frame, "阿米娅"))
        frame.hit.side_effect = None
        frame.hit.return_value = True
        self.assertIsNone(opening._confirm(frame, "大帝"))
        self.assertEqual(opening._confirm(frame, "阿米娅"), (1103, 659, 1, 1))
        for rows in ([], [button, button], [NS(text="取消准备", score=.99)],
                     [NS(text="确认选择", score=.7)]):
            frame.rows.return_value = rows
            self.assertIsNone(opening._confirm(frame, "阿米娅"))


def replay():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    kit = APP / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    os.environ["PATH"] = str(kit / "runtime") + os.pathsep + os.environ["PATH"]
    import desktop_briefing
    from desktop_worker import DesktopLive, STYLES, install_checks, prepare_config, select_style
    from harness.launch import parse_launch
    with tempfile.TemporaryDirectory() as cfg:
        config = prepare_config(sample().req, Path(cfg), "offline")
        with patch.object(sys, "argv", [sys.argv[0], "--attach", "--config", str(config)]):
            options = parse_launch(live=True)
        from harness.config import settings
        a = settings("live")
        a.start = options.start
        assert a.start == "attach" and a.multi and a.games == 1 and not a.loop and not a.restart
    import numpy as np
    from PIL import Image
    from harness.live import Live, Rules, load, NEWSIM_CATALOG, GameState
    from harness.adapters.alpha import AlphaBackend
    from harness.screen import capture, commander, live_bridge
    from harness.screen.native import OfflineController
    from harness.screen.session import run

    def frame(kind):
        file = ("training034-" + kind[6:]) if kind.startswith("guide-") else ("joint034-" + kind)
        with Image.open(ROOT / ".runtime/trial10" / (file + ".png")) as im:
            return np.asarray(im.convert("RGB").resize((1280, 720)))[:, :, ::-1].copy()

    class Static(OfflineController):
        preview = "commander"

        def goto(self, kind):
            self.kind, self.image = kind, frame(kind)

        def click(self, x, y, *args):
            self.taps.append((self.kind, x, y))
            if self.kind == "rq":
                self.goto("select")
            elif self.kind == "select":
                self.goto(self.preview)
            elif self.kind == "commander":
                self.goto("amiya")
            elif self.kind == "squad2" and y > 600:
                self.goto("sready")
            return True

        def touch_down(self, contact, x, y, *args):
            return self.click(x, y)

        def touch_up(self, *args):
            return True

    class Sim(DesktopLive, Live):
        # Do not instantiate the device, engine, policy or disk logging layer.
        def __init__(self, session):
            self.__dict__.update(vars(sample()))
            self.state = GameState(game=0, mode_id=STANDARD, incomplete_bonds=[],
                                   pending_opening={"modeId": STANDARD})
            self.facts.update(screen="briefing", phaseNode=None)
            self.gd = load(NEWSIM_CATALOG).for_mode(STANDARD)
            self.rules = Rules(self.gd)
            self.backend = AlphaBackend(None)
            self.catalog_dir = settings("paths").catalog
            self.reader, self.tasker = session.reader, session.tasker
            self.events, self.primary_poll = Mock(), None
            self.log, self.save = Mock(), Mock()
            self.controller, self.report = ctrl, Mock()
            self.catalog = json.loads(STYLES.read_text(encoding="utf-8-sig"))
            self.style = select_style(self.req, self.catalog)
            self.a, self.log_dir = a, Path(tmp)
            self._match_start_owed = False

        def io_phase_entry(self, entry, override=None):
            # Recorded phase changes after the other players finish their turns.
            if entry == "Multi.WaitSquad" and ctrl.kind == "amiya":
                ctrl.goto("squad2")
            if entry == "Entry.LivePreparation" and ctrl.kind == "sready":
                ctrl.goto("r1")
            bounded = {entry: dict(timeout=1150, rate_limit=150), **(override or {})}
            return super().io_phase_entry(entry, bounded)

    ctrl = Static(frame("select"))
    assert ctrl.set_screenshot_use_raw_size(True)
    assert ctrl.post_connection().wait().succeeded
    install_checks(sample().guard)
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
          patch.object(capture, "connect", side_effect=AssertionError("No devices")),
          patch.object(commander, "build_card_templates", return_value=None)):
        session = capture.session(controller=ctrl, catalog=settings("paths").catalog, log_dir=Path(tmp))
        for kind in ("guide-first", "guide-f4", "guide-f8"):
            ctrl.goto(kind)
            ctrl.taps = []
            live = Sim(session)
            with unittest.TestCase().assertRaisesRegex(ValueError, "入门协议"):
                desktop_briefing.wait_for_briefing(live, timeout=3)
            assert not live._briefing_armed and not ctrl.taps
            print("Rejected same-title training briefing", kind, ctrl.taps)
        live = Sim(session)
        ctrl.goto("rq")
        ctrl.taps = []
        live.state = GameState()
        live.gd = load(NEWSIM_CATALOG)
        live.track = NS()
        live.facts = dict(start=a.start, hasCheckpoint=False, loop=a.loop, multi=a.multi,
                          confirm=False, limit=False, previous=None, collected=False, fullScan=False,
                          screen="unknown", rewardKind=None, rewardEffect=None)
        desktop_briefing.wait_for_briefing(live, timeout=3)
        assert live_bridge.dispatch(live, "Live.Step", live.facts) == "Live.Yield"
        assert live.facts["phaseNode"] == "Scene.Preparation"
        assert ctrl.kind == "r1" and live.observe() == "preparation"
        hud = live._observation
        assert hud["round"] == 1 and hud["canReady"] is True and hud["prepSeconds"] == 58
        assert live.state.band_id == live.command_band() == "band_amiya"
        assert live.state.pending_opening is None
        assert live.req["style"] == "leithanien" and "skillfulShip" in live.gd.mode_inactive_bonds
        assert live.style["id"] == "leithanien" and live.style["main"] == "lethaniaShip"
        note, choice = (call.kwargs for call in live.report.write.call_args_list[-2:])
        assert note["requestedStyle"] == note["style"] == "leithanien"
        assert note["styleFallbackReason"] is None
        assert choice["preferredCommander"] == "band_jesica" and choice["commander"] == "band_amiya"
        assert "杰西卡" in choice["commanderFallbackReason"]
        assert [tap[0] for tap in ctrl.taps] == ["rq", "select", "commander"] + ["squad2"] * 3
        assert 660 < ctrl.taps[1][1] < 770 and 1040 < ctrl.taps[2][1] < 1170
        assert 780 < ctrl.taps[3][1] < 925 and 1030 < ctrl.taps[4][1] < 1180
        assert ctrl.taps[5][2] > 600
        print("Live.Step -> Live.Yield", live.state.band_id, live.state.incomplete_bonds, ctrl.taps,
              note["requestedStyle"], "->", live.style["id"])
        summary = dict(offline=True, verifiedLive=False, deviceInputs=0, source="MuMu",
                       phase=live.facts["phaseNode"], round=hud["round"], prepSeconds=hud["prepSeconds"],
                       style=live.style["id"], modeId=live.state.mode_id,
                       preferredCommander=choice["preferredCommander"], commander=live.state.band_id,
                       virtualInputs=[k for k, _, _ in ctrl.taps])
        ctrl.taps = []
        ctrl.goto("sready")
        assert not run(session.tasker, "Entry.LiveSquad", {"Entry.LiveSquad": dict(timeout=50)}).succeeded
        assert not ctrl.taps
        for kind, skip, count in (("guide-f19", 0, 0), ("guide-f22", 0, 0),
                                  ("confirm", 0, 0), ("amiya", 0, 0), ("commander", 0, 0), ("select", 1, 1)):
            ctrl.goto(kind)
            ctrl.taps = []
            live = Sim(session)
            live.facts["phaseNode"] = "Multi.StrategyTurn"
            candidates = tuple(opening._candidates(live.gd, commander))
            with unittest.TestCase().assertRaises(ValueError):
                opening._choose(live, candidates[skip:])
            assert len(ctrl.taps) == count
            print("Rejected", kind, "skip", skip, ctrl.taps)
        # Even if the stage changes between selection and its confirmation,
        # no action from the previous frame can authorize the new scene.
        ctrl.goto("select")
        ctrl.preview = "guide-f22"
        ctrl.taps = []
        live = Sim(session)
        live.facts["phaseNode"] = "Multi.StrategyTurn"
        with unittest.TestCase().assertRaises(ValueError):
            opening.joint_commander(live)
        assert [k for k, _, _ in ctrl.taps] == ["select"] and live.state.band_id is None
        print("Stopped at training preview", ctrl.taps)
        ctrl.preview = "commander"
        ctrl.goto("select")
        ctrl.taps = []
        live = Sim(session)
        live.facts["phaseNode"] = "Multi.StrategyTurn"

        def check():
            if ctrl.kind == "commander":
                raise RuntimeError("stopped")

        live.guard.check = check
        with unittest.TestCase().assertRaisesRegex(RuntimeError, "stopped"):
            opening.joint_commander(live)
        assert len(ctrl.taps) == 1 and live.state.band_id is None
        print("Stopped before submit", ctrl.taps)
        if output := os.environ.get("ARK_EVIDENCE_OUTPUT"):
            folder = Path(output) / "opening"
            folder.mkdir(parents=True, exist_ok=True)
            name = "source.json" if APP == ROOT else "bundle.json"
            (folder / name).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if "--frames" in sys.argv:
        replay()
    else:
        unittest.main()
