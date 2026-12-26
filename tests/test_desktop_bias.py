"""Attribution checks for the desktop's same-cost preferences. No device or input."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from desktop_policy import prefer_core
from desktop_diagnostics import purchase_summary, unavailable_core


class TestShopExplanation(unittest.TestCase):
    def setUp(self):
        self.style = dict(id="test", status="rules", core=["甲", "乙"])
        self.chess = {"core": dict(name="甲"), "other": dict(name="丙")}
        self.slots = [dict(kind="chess", id=code, sold=False, price=4)
                      for code in ("other", "core")]
        shop = dict(level=4, slots=self.slots, rewardPhase=False)
        self.state = {"match": {"round": 9}, "self": dict(hand=[], board=[], funds=5, shop=shop)}
        self.row = dict(state=self.state, command=dict(name="buy", slot=0),
                        result=dict(submitted=True))

    def summary(self):
        before = deepcopy(self.row)
        value = purchase_summary(self.style, self.row, self.chess)
        self.assertEqual(self.row, before)
        return value

    def test_no_offer_price_and_item(self):
        self.slots[1]["sold"] = True
        self.assertEqual(self.summary()["kind"], "no_core")
        self.slots[1]["sold"] = False
        self.slots[0]["price"] = 3
        self.assertEqual(self.summary()["kind"], "no_same_cost")
        self.assertIsNone(prefer_core(self.style, self.row["command"], self.state, self.state, self.chess))
        self.slots[0]["kind"] = "item"
        self.assertEqual(self.summary()["kind"], "item")

    def test_eligible_without_level_gate_and_keep_original_core(self):
        self.assertEqual(prefer_core(self.style, self.row["command"], self.state, self.state, self.chess), 1)
        self.assertEqual(self.summary()["visibleCore"], ["甲"])
        self.row["command"]["slot"] = 1
        self.assertEqual(self.summary()["kind"], "original_core")
        self.assertIsNone(prefer_core(self.style, self.row["command"], self.state, self.state, self.chess))

    def test_require_submitted_switch(self):
        self.row.update(decisionSource="style", proposedCommand=self.row["command"],
                        command=dict(name="buy", slot=1))
        self.assertEqual(self.summary()["kind"], "switched")
        self.row["result"]["submitted"] = False
        self.assertEqual(self.summary()["kind"], "other_guard")
        self.slots[1]["price"] = None
        self.assertEqual(self.summary()["kind"], "unknown")

    def test_sale_and_unrelated_action(self):
        self.row.update(command=dict(name="sell", uid=56), result={"name": "甲"})
        self.assertEqual(self.summary()["coreSold"], "甲")
        self.assertEqual(self.summary()["kind"], "sold_core")
        self.row.update(command=dict(name="refresh"))
        self.assertEqual(self.summary()["kind"], "idle")
        self.assertIsNone(self.summary()["coreSold"])
        self.assertEqual(purchase_summary(self.style, {}, self.chess)["kind"], "idle")

    def test_n17_disables_pepe_not_whole_style(self):
        kit = ROOT / ".runtime/ark-full/ArkHarness"
        if not (kit / "data/catalog-newsim.json").is_file():
            self.skipTest("requires local ArkHarness catalogue")
        sys.path.insert(0, str(kit))
        from harness.catalog import GameData, NEWSIM_CATALOG
        from harness.planning.rules import Rules
        rules = Rules(GameData(NEWSIM_CATALOG).for_mode("mode_single_17"))
        styles = json.loads((ROOT / "client/data/styles.json").read_text("utf8"))
        court = next(s for s in styles if s["id"] == "court")
        disabled = {"yanShip", "sargonShip", "victoriaShip", "kazimierzShip", "iberiaShip"}
        self.assertEqual(unavailable_core(court, rules, disabled), ["佩佩"])
        self.assertEqual(unavailable_core(court, rules, {"skillfulShip"}), [])


if __name__ == "__main__":
    unittest.main()
