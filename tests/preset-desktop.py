"""Offline desktop preset contract. Run with python -B tests/preset-desktop.py.

Use ArkHarness's actual card catalogue and action IDs, but synthetic shops and
a fixed proposed purchase. No model, client, ADB, or screenshot is started.
"""
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import desktop_policy
from desktop_pivot import Pivot
from desktop_worker import DesktopLive, KIT, STYLES, select_style

sys.path.insert(0, str(KIT))
from harness.core.actions import ACT, action_name

STYLES_LIST = json.loads(STYLES.read_text("utf-8-sig"))
BY_ID = {style["id"]: style for style in STYLES_LIST}
RULES = {"court", "xiexu", "sargon", "leithanien", "vision", "siracusa", "kjerag",
         "ursus", "precision", "assist", "victoria", "iberia", "yan"}
STUDY = {"meter", "limit"}
RAW = json.loads((KIT / "data/catalog-newsim.json").read_text("utf-8-sig"))["raw"]
CHESS = RAW["chess"]
CARDS = {c["name"]: c for c in CHESS.values() if c.get("visible") and not c["isGolden"]}
BUY = {"name": "buy", "slot": 0}


def shop_for(style, name):
    core = CARDS[name]
    other = next(c for n, c in CARDS.items()
                 if n not in style["core"] and c["price"] == core["price"])
    slots = [dict(kind="chess", id=c["chessId"], sold=False, price=c["price"])
             for c in (other, core)]
    own = dict(funds=8, lp=10, hand=[], board=[], bonds=[], canReady=True,
               shop=dict(level=6, slots=slots, rewardPhase=False))
    return {"self": own, "match": dict(round=5, disabledBonds=[])}


class FixedProposal:
    """Stand in for the underlying model and its device state."""
    policy_action_name = staticmethod(action_name)

    def __init__(self, style, view):
        self.style = style
        self.req = {"mode": "solo"}
        self.a = SimpleNamespace(multi=False)
        self.guard = self.track = self.report = Mock()
        self.gd = SimpleNamespace(raw=RAW, chess=CHESS.__getitem__, mode_inactive_bonds=(),
                                  boss_round=13, hidden_round=14)
        self.state = SimpleNamespace(dirty_areas=[], shop_level_uncertain=False,
                                     _deadline=None, sold_bases=set())
        self.model_state = view
        self._shop_open = True
        self.facts = {}

    def io_decide(self):
        self.state.round = self.model_state["match"]["round"]
        self.observed = deepcopy(self.model_state)
        self.command = BUY.copy()
        self.action = ACT["BUY"]
        self.row = dict(action=action_name(self.action))


class OfflineSession(DesktopLive, FixedProposal):
    pass


class Presets(unittest.TestCase):
    def test_request_and_catalogue(self):
        self.assertEqual(len(STYLES_LIST), len(RULES | STUDY))
        self.assertEqual(set(BY_ID), RULES | STUDY)
        for key, style in BY_ID.items():
            with self.subTest(style=key):
                self.assertEqual(style["status"], "rules" if key in RULES else "study")
                self.assertIn(style["main"], RAW["bonds"])
                self.assertIn(style["commander"], RAW["bands"])
                self.assertTrue(style["core"])
                self.assertTrue(set(style["core"]).issubset(CARDS))
                self.assertEqual(desktop_policy.blocked_main(style, RAW["bonds"], [style["main"]]),
                                 RAW["bonds"][style["main"]]["isCore"])
                for mode in ("solo", "joint"):
                    req = dict(device="pc", token="1:1", mode=mode, style=key)
                    if key in STUDY:
                        with self.assertRaises(ValueError):
                            select_style(req, STYLES_LIST)
                    else:
                        self.assertIs(select_style(req, STYLES_LIST), style)

    def test_every_core_at_equal_price(self):
        for key, style in BY_ID.items():
            for name in style["core"]:
                with self.subTest(style=key, name=name):
                    view = shop_for(style, name)
                    result = desktop_policy.prefer_core(style, BUY, view, deepcopy(view), CHESS)
                    self.assertEqual(result, 1 if key in RULES else None)

    def test_buy_guards(self):
        for key in sorted(RULES):
            style = BY_ID[key]
            name = style["core"][0]
            with self.subTest(style=key):
                view = shop_for(style, name)
                seen = deepcopy(view)
                own = view["self"]
                slots = own["shop"]["slots"]

                def pick(command=BUY, **kw):
                    return desktop_policy.prefer_core(style, command, view, seen, CHESS, **kw)

                self.assertEqual(pick(seconds=21), 1)
                self.assertIsNone(pick(seconds=20))
                self.assertIsNone(pick(sold_bases={CARDS[name]["baseId"]}))
                for action in ("refresh", "level", "sell", "move", "ready"):
                    self.assertIsNone(pick({"name": action}))
                self.assertIsNone(pick({"name": "buy", "slot": 1}))
                own["board"] = [{"id": slots[0]["id"]}]
                self.assertIsNone(pick())
                own["board"] = [{"id": CARDS[name]["goldenId"]}]
                self.assertIsNone(pick())
                own["board"] = []
                own["hand"] = [{"id": slots[1]["id"]}] * 10
                self.assertIsNone(pick())
                own["hand"] = []
                self.assertEqual(pick(), 1)
                seen["self"]["shop"]["slots"][1]["sold"] = True
                self.assertIsNone(pick())
                seen = deepcopy(view)
                seen["self"]["funds"] -= 1
                self.assertIsNone(pick())
                seen = deepcopy(view)
                seen["match"]["round"] += 1
                self.assertIsNone(pick())
                seen = deepcopy(view)
                seen["self"]["shop"]["rewardPhase"] = True
                self.assertIsNone(pick())
                slots[1]["price"] += 1
                seen = deepcopy(view)
                self.assertIsNone(pick())

    def test_worker_limits_one_replacement_per_round(self):
        style = BY_ID["court"]
        view = shop_for(style, style["core"][0])
        session = OfflineSession(style, view)
        for rnd, expected in ((5, 1), (5, 0), (6, 1)):
            view["match"]["round"] = rnd
            session.io_decide()
            self.assertEqual(session.command["slot"], expected)
            self.assertEqual(session.action, ACT["BUY"] + expected)
        session.a.multi = True
        session.req["mode"] = "joint"
        view["match"]["round"] = 7
        session.io_decide()  # No confirmed countdown in joint mode.
        self.assertEqual(session.command, BUY)

    def test_optional_pivot_to_each_playable_style(self):
        for key in sorted(RULES):
            with self.subTest(style=key):
                target = BY_ID[key]
                start = BY_ID["xiexu" if key == "court" else "court"]
                name = next(n for n in target["core"] if n not in start["core"])
                view = shop_for(target, name)
                view["self"].update(
                    bandId=target["commander"],
                    hand=[dict(kind="chess", id=CARDS[n]["chessId"]) for n in target["core"]],
                    bonds=[dict(bondId=target["main"], layers=20, active=True)])
                session = OfflineSession(start, view)
                session.pivot = Pivot(STYLES_LIST)
                session.io_decide()
                self.assertIs(session.style, start)
                view["match"]["round"] += 1
                session.io_decide()
                self.assertIs(session.style, target)
                self.assertEqual(session.row["pivot"]["target"], key)
                self.assertEqual(session.row["preferredName"], name)
                self.assertEqual(session.command, {"name": "buy", "slot": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
