"""Offline verification of the desktop replay against the independent JS guard."""
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
from desktop_joint_trial import assess, check, OfflineSpecialist
from desktop_clock import PrepClock


class JointTrial(unittest.TestCase):
    def test_clock_parity(self):
        clock = PrepClock()
        for boss in (True, False):
            reserve = 26 if boss else 12
            for n in range(4):
                for steps, kind in [(1,"aim"), (2,"clear")]:
                    q = dict(kind=kind, old="异客", name="薇薇安娜", oldCount=1, damage=2,
                             power=3, cost=0, reserve=reserve, priorMoves=n, left=100)
                    result = assess(["薇薇安娜"], q)
                    budget = clock.layout_reserve(n+steps,boss=boss)-clock.layout_reserve(n,boss=boss)
                    self.assertAlmostEqual(result["seconds"],budget)
                    q["left"] = reserve + result["seconds"]
                    self.assertEqual(assess(["薇薇安娜"], q)["reasons"], ["readyReserve"])
                    q["left"] += .001
                    self.assertTrue(assess(["薇薇安娜"], q)["allow"])

    def test_protect_core(self):
        q = dict(kind="clear", old="佩佩", oldCount=2, name="隐德来希", damage=-1.37, power=-1.374,
                 cost=0, left=20.477, reserve=12)
        self.assertEqual(assess(["佩佩"], q)["reasons"], ["weakerCoreSwap"])
        self.assertEqual(assess(["佩佩"], dict(q, oldCount=1, damage=2, power=1))["reasons"], ["lastCore"])
        with self.assertRaises(ValueError):
            assess(["佩佩"], dict(q, win=True))

    def test_trial_and_inputs(self):
        local = ROOT == BUNDLE
        lab = BUNDLE / "client/data/lab"
        path = ROOT / "client/data/squad-10-guard-checks.json" if local else lab / "guard-checks.json"
        trial = json.loads(path.read_text(encoding="utf-8"))
        model = ROOT / "runs/desktop-lab/squad-10/model.json" if local else lab / "model.json"
        session = OfflineSpecialist()
        session.select(model)
        styles = {s["id"]: s["core"] for s in json.loads((BUNDLE/"client/data/styles.json").read_text(encoding="utf-8"))
                  if s["id"] in ("court","leithanien")}
        self.assertFalse(trial["live"])
        self.assertEqual(trial["pairs"],60)
        self.assertEqual(len(trial["cases"]),15)
        seen = set()
        for sample in trial["cases"]:
            self.assertNotIn(sample["seed"], seen)
            seen.add(sample["seed"])
            item = {k:v for k,v in sample.items() if k not in ("score","take","expected")}
            result = check(session, styles, item)
            self.assertAlmostEqual(result["score"], sample["score"])
            self.assertEqual(result["take"], sample["take"])
            self.assertEqual(result["checks"], sample["expected"])
            with self.assertRaises(ValueError):
                check(session, styles, dict(item, mode="mode_single_20"))
            if item["inputs"]:
                bad = dict(item,inputs=[dict(item["inputs"][0],priorMoves=2)])
                with self.assertRaises(ValueError):
                    check(session, styles, bad)


if __name__ == "__main__":
    unittest.main()
