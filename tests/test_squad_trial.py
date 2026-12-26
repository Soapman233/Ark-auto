"""No device or subprocess. Simulate a choice followed by the native receipt."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from squad_trial import Trial, MODEL, eligible, context, verify_m11
from squad_trial_report import receipt_matches, quantiles


class TrialCases(unittest.TestCase):
    def setUp(self):
        live = self.live = Trial()
        live.state = SimpleNamespace(round=10, actions=4, freezes=0, game=0, dirty_areas=set())
        live.trial = Mock()
        live.backend = SimpleNamespace(turn=(0, 10), counts=dict(buys=1, sells=0, refreshes=2),
                                       fielded={6}, benched={7})
        live.before = context(live.backend, live.state, 10)
        live.backend.counts["refreshes"] += 1
        live.backend.benched.add(4)
        live.pending_trial = dict(before=live.before, cmd=dict(name="buy", slot=1), id="abc", round=10,
                                  act=dict(kind="buy", idx=1), biased=None)
        self.event = dict(commandId="abc", command=dict(name="buy", slot=1), decisionSource="squad-10",
                          decision="prep", round=10, state={"self": {"shop": {"slots": [None, {"id":"A", "price":2}]}}},
                          result=dict(round=10, slot=1, submitted=True, id="A", price=2))

    def test_digest_and_readonly(self):
        good = dict(ok=True, modelSha256=MODEL, mode="mode_single_18", style="leithanien", blocked=[], readOnly=False,
                    take=True, first=dict(take=True), commands=[{}])
        self.assertTrue(eligible(good))
        for change in (dict(modelSha256="unknown"), dict(mode="mode_single_20"), dict(blocked=["history"]),
                       dict(readOnly=True), dict(first=None), dict(take=False), dict(commands=[])):
            self.assertFalse(eligible(dict(good, **change)))

    def test_commit_once(self):
        live = self.live
        live.confirm_trial(dict(commandId="other", decision="log", result={}))
        self.assertIsNotNone(live.pending_trial)
        live.confirm_trial(self.event)
        live.confirm_trial(self.event)
        live.trial.record.assert_called_once()
        self.assertEqual(live.backend.counts, dict(buys=2, sells=0, refreshes=2))
        self.assertEqual(live.backend.benched, {7})
        self.assertEqual(live._biased_round, 10)

    def test_drop_duplicate_and_wrong_price(self):
        for patch in (dict(alreadyTracked=True), dict(submitted=False), dict(price=1), dict(slot=0),
                      dict(round=11), dict(id="B")):
            event = dict(self.event, result=dict(self.event["result"], **patch))
            self.assertFalse(receipt_matches(self.event["command"], event))
        self.live.confirm_trial(dict(self.event, result="unknown"))
        self.live.trial.abort.assert_called_once()
        self.assertIsNone(self.live.pending_trial)
        self.assertEqual(self.live.backend.counts, dict(buys=1, sells=0, refreshes=2))

    def test_interruption_before_receipt(self):
        self.live.confirm_trial({"decision":"prep recovery"})
        self.live.trial.abort.assert_called_once()
        self.assertEqual(self.live.backend.benched, {7})
        self.live.trial.record.assert_not_called()

    def test_reward_merge_transient(self):
        self.live.pending_trial = None
        self.live.state.dirty_areas = {"board", "hand"}
        self.live.row = dict(alphaArk={}, commandId="x", state={"self":{
            "deployCount": 1, "board": [{"kind":"chess"}, {"kind":"chess"}]}})
        self.live.review("offer")
        self.live.trial.call.assert_not_called()
        self.live.trial.record.assert_called_once()
        self.assertEqual(self.live.row["state"]["self"]["deployCount"], 1)

    def test_ordinary_equipment(self):
        cmd = dict(name="equip", itemUid=5, targetUid=3)
        event = dict(round=7, result={"target":3,"item":5,"attachmentVerified":False})
        self.assertFalse(receipt_matches(cmd, event))
        event["result"]["attachmentVerified"] = True
        self.assertTrue(receipt_matches(cmd, event))

    def test_context_resets(self):
        old = context(self.live.backend, self.live.state, 11)
        self.assertEqual(old["fielded"], [])
        self.assertEqual(old["stats"]["buys"], 0)
        self.assertEqual(quantiles(range(1, 21))["p95"], 19)

    def test_normal_and_hidden_terrain_are_distinct(self):
        root = Path(__file__).resolve().parents[1] / ".runtime/trial10"
        names = ["round1b", "r8-shop", "r14-end", "r15-shop", "select18", "final"]
        if not all((root / (name + ".png")).is_file() for name in names):
            self.skipTest("local N18 screenshots unavailable")
        import numpy as np
        from PIL import Image
        for name in names:
            with Image.open(root / (name + ".png")) as frame:
                bgr = np.asarray(frame.convert("RGB"))[:, :, ::-1]
            self.assertEqual(verify_m11(bgr), name in names[:2], name)
            self.assertEqual(verify_m11(bgr, hidden=True), name in names[2:4], name)


if __name__ == "__main__":
    unittest.main()
