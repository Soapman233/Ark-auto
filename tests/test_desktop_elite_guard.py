"""Paired desktop removal decisions with native tracker IDs and offline receipts."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_core_guard import (
    CHESS, GD, Fixture, Track, action_name, card, decode, derive_bonds,
)
from desktop_core_guard import STYLES, observe_core_guard, protect_core, reconnect_conflicts
from desktop_joint_audit import _core_evidence
from desktop_recovery import _before_scan, _record_conflicts


MODES = ("mode_single_20", "mode_multi_abyss")


def roster(mode, style, elite, spares, *, field_spare=None):
    """Use the same first core as the sale/withdrawal target in each pair."""
    live = Fixture(style=style, joint=mode == MODES[1])
    live.gd = GD.for_mode(mode)
    live.model_state["config"]["modeId"] = live.state.mode_id = mode
    own = live.model_state["self"]
    live.state.band_id = own["bandId"] = "band_bonus"
    names = live.style["core"]
    own["board"] = [dict(card(n, i+1, elite and i == 0), row=9, col=i+2, dir="RIGHT")
                    for i, n in enumerate(names)]
    if field_spare is not None:
        own["board"].append(dict(card(names[0], 5, field_spare), row=9, col=6, dir="RIGHT"))
    own["deployCap"] = own["deployCount"] = len(own["board"])
    own["deployTiles"] = {f"9,{i+2}": "melee" for i in range(len(own["board"]))}
    own["hand"] = [card(names[0], 50+i, level) for i, level in enumerate(spares)] + [None]*(10-len(spares))
    live.track = Track(live.gd)
    live.track.calibrate(live.model_state)
    own.update(live.track.to_screen(include_overflow=True)["self"])
    own["bonds"] = [dict(b, layers=87) for b in derive_bonds(own["board"], live.gd, own["hand"])]
    live.observed = deepcopy(live.model_state)
    action = dict(kind="sell", uid=own["board"][0]["uid"])
    live.action, live.command = decode(action, own)
    live.row["alphaArk"]["action"] = action
    live.row.update(action=action_name(live.action), actionId=live.action, command=live.command)
    return live


class EliteGuardTests(unittest.TestCase):
    def test_spare_must_match_id_and_cover_rank(self):
        # Ordinary duplicates and a strong spare must keep their original command.
        for mode in MODES:
            for style in sorted(STYLES):
                for bench in (False, True):
                    for elite, spares, disputed, expected in (
                            (True, [False], False, True),
                            (True, [True], False, False),
                            (False, [False], False, False),
                            (False, [True], False, False),
                            (True, [False, True], False, False),
                            (True, [True], True, True)):
                        with self.subTest(mode=mode, style=style, bench=bench, elite=elite,
                                          spares=spares, disputed=disputed):
                            live = roster(mode, style, elite, spares)
                            own = live.model_state["self"]
                            uid = own["board"][0]["uid"]
                            if bench:
                                live.bench(uid)
                                live.backend.counts["sells"] = 0
                            if disputed:
                                live.core_conflicts = {own["hand"][0]["uid"]: live.style["core"][0]}
                            previous, proposed = deepcopy(live.model_state), deepcopy(live.command)
                            self.assertEqual(protect_core(live), expected)
                            self.assertEqual(live.model_state, previous)
                            self.assertEqual(live.backend.counts["sells"], int(not bench and not expected))
                            self.assertEqual(live.backend.benched, {uid} if bench and not expected else set())
                            if not expected:
                                self.assertEqual(live.command, proposed)
                                self.assertNotIn("coreGuard", live.row)
                                continue
                            self.assertEqual(live.command, {"name": "end"})
                            self.assertEqual(live.row["proposedCommand"], proposed)
                            self.assertEqual(live.row["coreGuard"]["uid"], uid)
                            event = live.receipt()
                            self.assertTrue(observe_core_guard(live, event))
                            self.assertFalse(observe_core_guard(live, event))
                            if live.a.multi:
                                self.assertTrue(_core_evidence(event))

    def test_field_copy_has_the_same_rank_rule(self):
        for mode in MODES:
            for target, backup in ((False, False), (False, True), (True, True), (True, False)):
                with self.subTest(mode=mode, target=target, backup=backup):
                    live = roster(mode, "leithanien", target, [], field_spare=backup)
                    self.assertEqual(protect_core(live), target and not backup)

    def test_weaker_spare_does_not_authorize_unverified_ready(self):
        for mode in MODES:
            live = roster(mode, "leithanien", True, [False])
            live.state.dirty_areas.add("board")
            self.assertFalse(protect_core(live))
            self.assertNotIn("coreGuard", live.row)
            live.guard.check.assert_not_called()

    def test_downgraded_tile_uses_new_tracker_uid(self):
        for mode in MODES:
            for bench in (False, True):
                with self.subTest(mode=mode, bench=bench):
                    live = roster(mode, "leithanien", False, [False])
                    own = live.model_state["self"]
                    target = own["board"][0]
                    name = CHESS[target["id"]]["name"]
                    old = _before_scan(live)
                    # Use unrelated tracker numbers. Only the current tile's UID is disputed.
                    old["track"]["board"]["9,2"].update(card(name, 91, True))
                    before = deepcopy(live.model_state)
                    report = {}
                    _record_conflicts(live, old, live.model_state, report)
                    uid = target["uid"]
                    self.assertEqual(report, {"coreConflicts": {uid: name}})
                    if bench:
                        live.bench(uid)
                    saved = deepcopy(live.command)
                    with self.assertRaisesRegex(ValueError, "身份冲突"):
                        protect_core(live)
                    self.assertEqual(saved, live.command)
                    self.assertEqual(before, live.model_state)
                    live.guard.check.assert_not_called()

    def test_rank_changes_require_a_unique_unchanged_slot(self):
        for case in ("same", "upgrade", "equipment", "otherRound", "duplicateUid", "zeroUid", "otherTile"):
            with self.subTest(case=case):
                live = roster(MODES[1], "court", case == "upgrade", [])
                old, view = _before_scan(live), deepcopy(live.model_state)
                prior = old["track"]["board"]["9,2"]
                prior.update(card(live.style["core"][0], 91, case not in ("same", "upgrade")))
                current = view["self"]["board"][0]
                if case == "equipment":
                    prior["items"] = ["unresolved"]
                elif case == "otherRound":
                    old["state"]["round"] -= 1
                elif case == "duplicateUid":
                    current["uid"] = view["self"]["board"][1]["uid"]
                elif case == "zeroUid":
                    current["uid"] = 0
                elif case == "otherTile":
                    old["track"]["board"]["9,3"].update(card("霜叶", 92))
                self.assertEqual(reconnect_conflicts(old, view, CHESS, live.style), {})


if __name__ == "__main__":
    unittest.main()
