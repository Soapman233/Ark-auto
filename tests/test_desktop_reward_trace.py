"""The R7 incident is always an archived double tap, never a positive receipt."""
from copy import deepcopy
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tools"), str(APP/".runtime/ark-full/ArkHarness")]
import desktop_reward_trace as evidence
import ladder_recovery


class RewardTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = evidence.trace()
        base = evidence.BASE
        move, cls.paid, cls.stop = [json.loads(line) for line in (base/"game00/decisions.jsonl").read_bytes().splitlines()][-3:]
        pid = json.loads((base.parents[1]/"status.json").read_text("utf-8-sig"))["pid"]
        cls.window = (move["t"], cls.stop["t"], pid)
        cls.events = list(evidence._read_window(base/"maa", *cls.window))

    def test_paid_and_free_card_are_different_tasks(self):
        data = self.report
        self.assertEqual(data["paid"]["id"], "chess_char_1_10_a")
        self.assertEqual(data["paid"]["price"], 2)
        self.assertEqual(data["selected"],dict(slot=3,screenSlot=4,round=7,shopLevel=3,fundsBefore=2,
                                               kind="chess",price=0,id="chess_char_4_01_a"))
        self.assertEqual(data["command"],dict(name="reward",slot=3))
        self.assertEqual(data["commandSource"], "inferredFromAlphaArkRewardSlot")
        self.assertEqual(data["observed"]["self"]["deployCount"],7)
        self.assertEqual(data["observed"]["self"]["deployCap"],8)
        self.assertEqual(data["shopEvidence"]["3"]["confidence"],0.999541)
        self.assertEqual([e["action"] for e in data["paidClicks"]],["Shop.BuySlot","Shop.BuyPopup"])
        self.assertEqual([e["point"] for e in data["rewardClicks"]],[[1013,617],[1013,617]])
        self.assertEqual([e["time"][-12:] for e in data["rewardClicks"]],["00:09:16.204","00:09:16.866"])
        self.assertEqual(data["repeatGapMs"],662)
        self.assertTrue(data["taskCompleted"])
        self.assertFalse(data["rewardSubmitSucceeded"])
        self.assertEqual(data["failedLists"],13)
        self.assertFalse(data["submitted"])
        self.assertIsNone(data["serverAward"])
        self.assertEqual(data["timeout"],dict(elapsedMs=2525,limitMs=2500))

    def test_native_alpha_preserves_shop_slot_even_when_observation_is_compact(self):
        from harness.adapters.alpha import AlphaBackend, decode
        from harness.screen.read import shop_reward_choices
        data = self.report
        view = deepcopy(data["observed"])
        shop = view["self"]["shop"]
        index = data["observedRewardIndex"]
        self.assertEqual(index, 2)
        card = shop["rewardOffer"]["slots"][index]
        self.assertEqual(card["id"], data["selected"]["id"])
        choices = shop_reward_choices(shop["slots"], min_cards=1, kind=card["kind"],
                                      reward_phase=bool(shop["rewardPending"]))
        adapter = AlphaBackend(None)
        self.assertEqual(adapter.capabilities.reward_slots, 6)
        phase, _, screen_slots = adapter.reward_view(view, choices)
        self.assertEqual(phase, "reward")
        self.assertEqual(screen_slots, {1:1,2:2,3:3})
        policy_slots = [i for i, mapped in screen_slots.items() if mapped == data["selected"]["slot"]]
        self.assertEqual(policy_slots,[3])
        slot = policy_slots[0]
        self.assertEqual(shop["rewardOffer"]["slots"][slot], card)
        self.assertNotEqual(shop["rewardOffer"]["slots"][index], card)
        _, command = decode(dict(kind="offer",idx=slot),view["self"])
        self.assertEqual(command, data["command"])
        self.assertEqual(data["position"]["screenIndex"],4)

    def test_historical_trace_fails_current_single_tap_gate(self):
        data = self.report
        node_rows = data["nodes"]
        order = NS(slot=3,expected_id=data["selected"]["id"],expected_price=0,expected_round=7,reward_kind="chess")
        def classify(seq):
            return ladder_recovery._selected(evidence.as_job(seq),order,
                lambda nodes,name:dict(purchase=data["selected"],position=data["position"]))
        self.assertIsNone(classify(node_rows))
        # Counterfactual only. The original archive contains a reopen and another click.
        single = node_rows[:3]+node_rows[5:]
        self.assertEqual(classify(single), data["selected"])
        order.expected_round = 6
        self.assertIsNone(classify(single))

    def test_reject_missing_reopen_duplicate_and_injected_confirm(self):
        for case in ("missing","duplicate","wrong_target","fake_confirmation","wrong_round","timeout"):
            events = deepcopy(self.events)
            second = next(e for e in events if e.kind=="action" and e.data["name"]=="__ScenePrivate.Shop.OpenSlot")
            if case == "missing":
                events.remove(second)
            elif case == "duplicate":
                events.append(second)
            elif case == "wrong_target":
                second.data["detail"]["point"]=[17,19]
            elif case == "fake_confirmation":
                other = deepcopy(second)
                other.data.update(name="Shop.BuyPopup", action_id=99)
                events.append(other)
            elif case == "wrong_round":
                node = next(e for e in events if e.kind=="node" and
                            (e.data.get("node_details") or {}).get("name")=="Screen.PrepObservation")
                sub = next(d for d in node.data["reco_details"]["detail"] if d["name"]=="Screen.Read")
                for hit in [sub["detail"]["best"], *sub["detail"]["filtered"]]:
                    hit["detail"]["state"]["match"]["round"] = 8
            else:
                next(e for e in events if e.kind=="timeout").data["elapsedMs"] = 1
            with self.subTest(case=case), self.assertRaises(ValueError):
                evidence._incident(events,self.paid,self.stop)

    def test_gzip_rotation_and_pid(self):
        lo,hi = [evidence._stamp(t).encode() for t in self.window[:2]]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with (evidence.BASE/"maa/maafw.log").open("rb") as source, gzip.open(folder/"maafw.1.log.gz","wb") as start, \
                    (folder/"maafw.log").open("wb") as end:
                for line in source:
                    if lo<=line[1:24]<=hi:
                        (start if line[12:24] < b"00:09:16.500" else end).write(line)
            report = evidence._incident(evidence._read_window(folder,*self.window),self.paid,self.stop)
            self.assertEqual(report["selected"],self.report["selected"])
            self.assertEqual([e["log"] for e in report["rewardClicks"]],["maafw.1.log.gz","maafw.log"])
            with self.assertRaisesRegex(ValueError, "process"):
                list(evidence._read_window(folder,*self.window[:2],1))

    def test_later_details_are_separate_from_acquisition(self):
        later = evidence.followup(self.report)
        self.assertFalse(later["sameRoundReceipt"] or later["acquisitionProven"])
        self.assertEqual([e["round"] for e in later["laterReads"]],[8,9,10])
        for e in later["laterReads"]:
            self.assertEqual(e["card"]["screenSlot"],8)
            self.assertEqual(e["card"]["id"],self.report["selected"]["id"])
            self.assertEqual(e["card"]["name"],"黑键")
            self.assertFalse(e["calibrationApplied"])
            self.assertEqual(e["remaining"],1)


if __name__ == "__main__":
    unittest.main()
