"""Cold-start allowance for chains of automatic rewards. No game client."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
from desktop_clock import PrepClock


def reserve(cmd, own, boss=False):
    return PrepClock().reserve(cmd, 40, rnd=1, boss=boss, view={"self": own})


class RewardBudget(unittest.TestCase):
    def test_sale_of_lucky_cant_start_at_19_seconds(self):
        for cid in ("chess_char_3_17_a", "chess_char_3_18_a", "chess_char_3_17_b", "chess_char_3_18_b"):
            for area in ("board", "hand", "temp"):
                own = {area: [None, dict(id=cid, uid=18), dict(id="ordinary", uid=12)]}
                self.assertEqual(reserve(dict(name="sell", uid=18), own), 39)
                self.assertEqual(reserve(dict(name="sell", uid=18), own, True), 53)
                self.assertEqual(reserve(dict(name="sell", uid=12), own), 18.2)
                self.assertEqual(reserve(dict(name="sell", uid=99), own), 39)

    def test_equip_classifies_item_only(self):
        cmd = dict(name="equip", itemUid=12, targetUid=8)
        for cid, budget in (("chess_item_4_01_e_a", 67), ("chess_item_4_15_e_b", 67),
                            ("chess_item_5_06_e_a", 67), ("chess_item_5_03_e_a", 42),
                            ("chess_item_2_06_e_b", 42), ("chess_item_5_04_e_b", 17.8)):
            own = dict(temp=[None, dict(uid=12, id=cid)], board=[dict(uid=8, id="chess_char_3_17_a")])
            self.assertEqual(reserve(cmd, own), budget)
            self.assertEqual(reserve(cmd, own, True), budget + 14)
            own["hand"] = [dict(uid=12, id="duplicate")]
            self.assertEqual(reserve(cmd, own), 67)

    def test_equipment_profile_matches_catalog(self):
        path = ROOT / ".runtime/ark-full/ArkHarness/data/catalog-newsim.json"
        raw = json.loads(path.read_text(encoding="utf8"))["raw"]
        profile = json.loads((BUNDLE / "client/data/joint-reserves.json").read_text(encoding="utf8"))
        def ids(keys):
            return {k for k, v in raw["items"].items() if any(b["key"] in keys for b in v.get("buffs", []))}
        self.assertEqual(set(profile["rewardItems"]), ids({"use_equip_spe_goods_first_bond",
            "use_equip_spe_goods_equip", "equip_tier_recr_gift", "equip_destory_skill_pool"}))
        self.assertEqual(set(profile["grantItems"]), ids({"use_equip_reward_same_tier",
            "use_equip_take_shop", "equip_destory_first_bond_char"}))
        for cid in profile["rewardSales"]:
            self.assertIn(raw["chess"][cid]["name"], {"吉星", "伊桑"})

    def test_merge_requires_distinct_bases_and_live_ledger(self):
        for band, need in (("band_bonus", 1), ("band_jesica", 2)):
            for other in range(3):
                track = SimpleNamespace(gd=SimpleNamespace(base_id_of=lambda cid: cid.split("_")[0]),
                                        _completes_chess_merge=lambda cid: cid != "lone")
                own = dict(bandId=band, shop=dict(slots=[dict(kind="chess", id="a", sold=False)]),
                           temp=[], hand=[], board=[dict(kind="chess", id=s) for s in
                           (["a", "a_alt", "lone"] + ["b", "b_alt"] * min(1, other) + ["c"] * (other == 2))])
                clock = PrepClock()
                want = 50.8 if other >= need else 39
                view = dict(self=own)
                self.assertEqual(clock.reserve(dict(name="buy", slot=0), 66, rnd=4,
                                               boss=False, view=view, track=track), want)
                self.assertEqual(clock.buy_reserve(0, view, boss=False, track=track), want)
                self.assertEqual(clock.buy_reserve(0, view, boss=True, track=track), want + 14)


if __name__ == "__main__":
    unittest.main()
