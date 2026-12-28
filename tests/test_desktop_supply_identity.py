"""A MuMu sampling receipt needs page identity even when card OCR fails."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import desktop_fastview as fast
import desktop_mumu_supply_view as view


def briefing(rnd=2):
    req = dict(device="adb", token="127.0.0.1:16384", mode="joint", modeId=view.STANDARD,
               commander="band_bonus", session="offline", start="jointBriefing")
    return NS(a=NS(multi=True), guard=NS(check=lambda: None, pc=False), req=req,
              state=NS(game=0, round=rnd, stage_id=view.STAGE, mode_id=view.STANDARD,
                       band_id=req["commander"], reconnecting=False, pending_action=None),
              facts=dict(screen="equipmentSelection", multi=True),
              report=NS(standard_wait=True, doc=dict(req, waitingBriefing=False)),
              _ready_attempt=(0, rnd), _desktop_verified_ready=(0, view.STANDARD, rnd),
              gd=NS(mode=dict(spRounds=[3, 9])))


def page(title="道具补给", *, score=.99, blocker=None):
    # MultiTurn intentionally disables peer OCR. The title still needs to be valid.
    hits = {"Supply.Screen", "Bounty.MultiTurn", blocker}
    def rows(node, *, roi):
        return [NS(text=title, score=score, box=(177, 24, 133, 49))] if title else []
    frame = NS(scene=lambda: "equipmentSelection", hit=hits.__contains__, rows=rows,
               image=NS(shape=(720, 1280, 3), dtype=NS(name="uint8")))
    state = dict(config=dict(modeId=view.STANDARD), match=dict(round=None), equipmentOffers=[])
    return view.frame_result(frame, None, state)


class SupplyIdentityTests(unittest.TestCase):
    def proof(self, live, result, during=None):
        def read(_):
            if during:
                during(live)
            return result
        with patch.object(fast, "_supply_frame", side_effect=read), self.assertRaisesRegex(
                RuntimeError, "^道具补给未核实本人回合"):
            view.handoff(live)
        # DesktopLive.log interrupts Ready before consuming the single-use receipt.
        live._desktop_verified_ready = None
        row = dict(screen="equipmentSelection", decision="stop", error=view.HANDOFF)
        proof = view.take_observation(live, row)
        self.assertIsNone(view.take_observation(live, row))
        return proof

    def test_partial_cards_no_peer_requires_exact_title(self):
        for title in (None, "机密商店", "悬赏决策", "战术决策", "道具补给?", "补给"):
            with self.subTest(title=title):
                result = page(title)
                self.assertIsNone(result["peerSupply"])
                self.assertIsNone(self.proof(briefing(), result))
        self.assertIsNone(self.proof(briefing(), page(score=.94)))
        self.assertIsNone(self.proof(briefing(), dict(state=page()["state"])))
        self.assertIsNotNone(self.proof(briefing(), page()))

    def test_conflicting_scene_nodes_do_not_authorize_sampling(self):
        for blocker in ("Recovery.Notice", "Result.EndPanel", "Scene.Obstruction", "Bounty.Screen",
                        "Tactic.Screen", "Screen.ReturnToDecision", "Screen.PrepHud"):
            with self.subTest(blocker=blocker):
                self.assertIsNone(self.proof(briefing(), page(blocker=blocker)))

    def test_only_rounds_before_registered_standard_supply(self):
        for n in range(1, 14):
            self.assertEqual(self.proof(briefing(n), page()) is not None, n in (2, 8))
        live = briefing(8)
        live.gd.mode.update(spRounds=[3])
        self.assertIsNone(self.proof(live, page()))

    def test_ready_must_match_game_mode_and_round_on_both_sides_of_read(self):
        for key, bad in (("_ready_attempt", None), ("_ready_attempt", (1, 2)),
                         ("_desktop_verified_ready", None), ("_desktop_verified_ready", (0, "other", 2)),
                         ("_desktop_verified_ready", (0, view.STANDARD, 1))):
            with self.subTest(key=key, bad=bad):
                live = briefing()
                original = getattr(live, key)
                setattr(live, key, bad)
                self.assertIsNone(self.proof(live, page(), lambda s: setattr(s, key, original)))
                self.assertIsNone(self.proof(briefing(), page(), lambda s: setattr(s, key, bad)))
        self.assertIsNone(self.proof(briefing(), page(), lambda s: setattr(s, "_desktop_ready_epoch", 1)))

    def test_unverified_source_cannot_be_fixed_after_scan(self):
        for key, bad in (("token", "other"), ("replay", True), ("stageId", "other"),
                         ("source", "external"), ("captureAfterSupply", True)):
            with self.subTest(key=key):
                live = briefing()
                live.req[key] = bad
                self.assertIsNone(self.proof(live, page(), lambda s: setattr(s, "req", briefing().req)))
                self.assertIsNone(self.proof(briefing(), page(), lambda s: s.req.update({key: bad})))


if __name__ == "__main__":
    unittest.main()
