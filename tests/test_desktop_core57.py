"""Offline only. Challenge one reserve identity during a same-round recovery."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_desktop_core_guard import CHESS, Fixture, card
from test_desktop_recovery import sample
from desktop_recovery import _before_scan, _record_conflicts
import desktop_core_guard as guard
from harness.core.modes import MULTI_MODES

STYLES = sorted(guard.STYLES | guard.JOINT_STYLES)
PC = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
MUMU = ROOT / "runs/desktop/joint034-live-01-b/live/alpha-ark"


def inputs():
    for device, directory, games in (("adb", MUMU, (1,)), ("pc", PC, (0, 2, 4, 5))):
        for game in games:
            path = directory / f"game{game:02d}/decisions.jsonl"
            if not path.is_file():
                continue
            for line, raw in enumerate(path.read_bytes().splitlines(), 1):
                r = json.loads(raw)
                if (r.get("decision") == "prep" and r["command"]["name"] == "sell"
                        and r["state"]["config"]["modeId"] in MULTI_MODES
                        and "handSlot" in r["result"]):
                    yield device, path.relative_to(ROOT).as_posix(), line, r


def challenge(r, sid):
    live = Fixture(row=r, style=sid, joint=True)
    view = live.model_state
    own = view["self"]
    live.state.band_id = own["bandId"]
    before = _before_scan(live)
    names = {CHESS[p["id"]]["name"] for p in own["board"] + own["hand"] if p and p["kind"] == "chess"}
    name = next(n for n in live.style["core"] if n not in names)
    idx = r["result"]["handSlot"]
    old = before["track"]["hand"][idx]
    assert old["uid"] == r["command"]["uid"]
    old.update(id=card(name, 1)["id"], uid=999)
    return live, before, name


def probe(live, before):
    report = {}
    _record_conflicts(live, before, live.model_state, report)
    saved = deepcopy(live.command)
    try:
        replaced = guard.protect_core(live)
    except ValueError as exc:
        if "身份冲突" not in str(exc):
            raise
        outcome = "blocked"
    else:
        outcome = "replaced" if replaced else "unchanged"
    assert live.command == saved and not live.guard.check.called
    return report.get("coreConflicts", {}), outcome


def replay():
    rows = []
    for device, path, line, r in inputs():
        results = []
        for sid in STYLES:
            live, before, name = challenge(r, sid)
            conflicts, outcome = probe(live, before)
            unchanged, _, _ = challenge(r, sid)
            report, control = probe(unchanged, _before_scan(unchanged))
            assert not report and control == "unchanged"
            if outcome == "blocked":
                assert conflicts == {r["command"]["uid"]: name}
            results.append(dict(style=sid, priorCore=name, outcome=outcome, control=control))
        rows.append(dict(device=device, path=path, line=line, round=r["round"], uid=r["command"]["uid"],
                         name=r["result"]["name"], slot=r["result"]["handSlot"], tests=results))
    tests = [t for row in rows for t in row["tests"]]
    return dict(module=sha256(Path(guard.__file__).read_bytes()).hexdigest(), sales=len(rows),
                conflicts=Counter(t["outcome"] for t in tests), controls=Counter(t["control"] for t in tests),
                rows=rows)


def basic():
    live = Fixture("霜叶", style="court", joint=True)
    live.state.band_id = "band_bonus"
    own = live.model_state["self"]
    own["bandId"] = live.state.band_id
    own["board"][1].update(card("白铁", 2))
    own["hand"][8] = card("褐果", 10)
    own["hand"][9] = card("角峰", 11)
    before = _before_scan(live)
    before["track"]["hand"][8] = card("佩佩", 90)
    return live, before


def after_rescan(sid="sargon"):
    from test_desktop_formation_guard import CASES, roster
    live = roster(sid)
    own = live.model_state["self"]
    live.state.holdings_round = live.state.round
    live.state.band_id = own["bandId"] = live.observed["self"]["bandId"] = "band_bonus"
    missing = next(n for n in live.style["core"] if n not in CASES[sid].split())
    own["hand"][9] = card(missing, 200)
    before = _before_scan(live)
    own["hand"][9] = card("褐果", 211)
    _record_conflicts(live, before, live.model_state, {})
    assert live.core_conflicts == {211: missing}
    own["hand"][9] = None  # The next decision's confirmed roster no longer has this UID.
    return live


class HandConflictTests(unittest.TestCase):
    def test_unknown_or_unrelated_conflicts_cannot_expire(self):
        for change in ("missing", "tracker", "game", "name", "mixed"):
            with self.subTest(change=change):
                live = after_rescan()
                if change == "missing": del live._reserve_origins
                if change == "tracker": live.track = deepcopy(live.track)
                if change == "game": live._reserve_origins[211] = (live.track, -1, *live._reserve_origins[211][2:])
                if change == "name": live.core_conflicts[211] = "霜叶"
                if change == "mixed": live.core_conflicts[999] = "霜叶"
                self.assertFalse(guard.protect_core(live))
                self.assertIn(999 if change == "mixed" else 211, live.core_conflicts)

    def test_verified_absence_restores_guard_for_another_core(self):
        for sid in ("sargon", "precision", "assist", "ursus", "kjerag", "siracusa", "vision", "yan"):
            with self.subTest(style=sid):
                live = after_rescan(sid)
                self.assertTrue(guard.protect_core(live))
                self.assertEqual(live.core_conflicts, {})
                self.assertEqual(live.command, {"name": "end"})

    def test_identity_moved_to_board_remains_protected(self):
        live = after_rescan()
        live.model_state["self"]["board"][2]["uid"] = 211
        self.assertFalse(guard.protect_core(live))
        self.assertEqual(live.core_conflicts, {211: "佩佩"})
        live.command = dict(name="sell", uid=211)
        with self.assertRaisesRegex(ValueError, "身份冲突"):
            guard.protect_core(live)

    def test_uncertain_or_incomplete_ledger_never_releases_conflict(self):
        for fault in ("dirty", "stale", "unapplied", "mismatch", "overflow", "band", "hud",
                      "slot", "duplicate", "unknown", "pending", "turn", "supplied"):
            with self.subTest(fault=fault):
                live = after_rescan()
                own = live.model_state["self"]
                if fault == "dirty": live.state.dirty_areas.add("hand")
                if fault == "stale": live.state.holdings_round -= 1
                if fault == "unapplied": live.facts["holdingsApplied"] = False
                if fault in ("mismatch", "overflow"):
                    ledger = deepcopy(own)
                    if fault == "mismatch": ledger["hand"][3] = card("褐果", 211)
                    else: ledger["temp"].append(card("褐果", 211))
                    live.track.to_screen = lambda **_: {"self": ledger}
                if fault == "band": live.state.band_id = "band_other"
                if fault == "hud": live.observed["match"]["round"] -= 1
                if fault == "slot": own["hand"].pop()
                if fault == "duplicate": own["board"][2]["uid"] = 2
                if fault == "unknown": own["board"][2]["id"] = "?"
                if fault == "pending": live.state.pending_action = {"action":"move"}
                if fault == "turn": live.backend.turn = (1, live.state.round)
                explicit = live.core_conflicts if fault == "supplied" else None
                self.assertFalse(guard.protect_core(live, conflicts=explicit))
                self.assertEqual(live.core_conflicts, {211: "佩佩"})

    def test_archive_and_controls(self):
        report = replay()
        if not report["sales"]:
            self.skipTest("No local multiplayer hand-sale archives")
        count = report["sales"] * len(STYLES)
        self.assertEqual(report["conflicts"], {"blocked": count})
        self.assertEqual(report["controls"], {"unchanged": count})

    @patch("desktop_recovery.perf_counter", return_value=100)
    def test_interrupted_sale_rechecks_new_uid_without_resending(self, _):
        source, old = basic()
        for pc in (False, True):
            live, _ = sample(False, pc=pc, joint=True)
            live.gd.raw = {"chess": CHESS}
            live.style = source.style
            current = source.model_state["self"]
            live.track.deployed_chess_count.return_value = len(current["board"])
            live.observed["self"]["deployCount"] = len(current["board"])
            live._removal.piece.id = old["track"]["hand"][8]["id"]
            live._removal.piece.uid = live.command["uid"] = 90
            live.track.to_screen.side_effect = [
                {"self": dict(board=current["board"], hand=old["track"]["hand"])}, {"self":current}]
            self.assertEqual(live.step(), "Live.Yield")
            result = live.log.call_args.args[0]["result"]
            self.assertEqual(result["continuation"], "redecide")
            self.assertFalse(result["inputReplayed"])
            self.assertEqual(result["coreConflicts"], {10: "佩佩"})
            live.ready_battle.assert_not_called()
            live.row, live.command = dict(decision="prep"), dict(name="sell", uid=10)
            with self.assertRaisesRegex(ValueError, "身份冲突"):
                guard.protect_core(live)
            live.command = dict(name="sell", uid=11)
            self.assertFalse(guard.protect_core(live))

    def test_scope_and_ambiguities(self):
        for mode in sorted(MULTI_MODES):
            for fault in ("clean", "sameName", "otherRound", "otherBand", "unknown", "newSlot", "shift",
                          "changedBoard", "twoSlots", "duplicateUid", "anotherCopy", "solo", "study", "malformed"):
                with self.subTest(mode=mode, fault=fault):
                    live, old = basic()
                    view = live.model_state
                    own = view["self"]
                    st = old["state"]
                    view["config"]["modeId"] = st["mode_id"] = mode
                    if fault == "sameName": own["hand"][8] = card("佩佩", 10, True)
                    if fault == "otherRound": st["round"] += 1
                    if fault == "otherBand": st["band_id"] = "band_amiya"
                    if fault == "unknown": own["hand"][8]["id"] = "?"
                    if fault == "newSlot": old["track"]["hand"][8] = None
                    if fault == "shift": own["hand"][7], own["hand"][8] = own["hand"][8], None
                    if fault == "changedBoard": own["board"][0].update(card("白铁", 1))
                    if fault == "twoSlots": own["hand"][9] = card("慕斯", 11)
                    if fault == "duplicateUid": own["hand"][9]["uid"] = 10
                    if fault == "anotherCopy":
                        old["track"]["hand"][9] = own["hand"][9] = card("佩佩", 11, True)
                    if fault == "solo": view["config"]["modeId"] = st["mode_id"] = "mode_single_20"
                    if fault == "study": live.style = dict(live.style, status="study")
                    if fault == "malformed": own["hand"].pop(0)
                    self.assertEqual(guard.reconnect_conflicts(old, view, CHESS, live.style),
                                     {10: "佩佩"} if fault == "clean" else {})

    def test_only_downgraded_reserve_uid_is_disputed(self):
        for mode in sorted(MULTI_MODES):
            for previous, current in ((True, False), (False, False), (True, True), (False, True)):
                with self.subTest(mode=mode, priorElite=previous, currentElite=current):
                    live, old = basic()
                    view = live.model_state
                    hand = view["self"]["hand"]
                    view["config"]["modeId"] = old["state"]["mode_id"] = live.state.mode_id = mode
                    old["track"]["hand"][8] = card("佩佩", 90, previous)
                    hand[8] = card("佩佩", 10, current)
                    # A second, untouched copy does not resolve the new UID's identity.
                    old["track"]["hand"][9] = hand[9] = card("佩佩", 11)
                    report = {}
                    _record_conflicts(live, old, view, report)
                    if not previous or current:
                        self.assertEqual(report, {})
                        continue
                    self.assertEqual(report, {"coreConflicts": {10: "佩佩"}})
                    self.assertIs(live._reserve_origins[10][0], live.track)
                    live.command = dict(name="sell", uid=10)
                    with self.assertRaisesRegex(ValueError, "身份冲突"):
                        guard.protect_core(live)
                    live.command = dict(name="sell", uid=11)
                    self.assertFalse(guard.protect_core(live))
                    self.assertEqual(hand[8], card("佩佩", 10))
                    live.guard.check.assert_not_called()


if __name__ == "__main__":
    if sys.argv[1:] in (["--record"], ["--prior"]):
        output = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment057"))/"core"
        output.mkdir(parents=True, exist_ok=True)
        report = replay()
        assert report["sales"] == 9
        report.update(offline=True, verifiedLive=False, deviceInputs=0)
        key = "prior" if "--prior" in sys.argv else "bundle" if os.environ.get("ARK_DESKTOP_REPLAY_ROOT") else "source"
        (output / f"{key}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
        print({k:v for k,v in report.items() if k != "rows"})
    else:
        unittest.main()
