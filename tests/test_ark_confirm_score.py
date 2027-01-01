"""Confirmation is independent of development and never makes a live decision."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_confirm_score as audit
from ark_confirm_board import totals
from ark_confirm_score import trial, ref


class ConfirmTest(unittest.TestCase):
    def test_seed_exclusion_and_range(self):
        blocks = trial.schedule(101, [100, 581])
        self.assertEqual([b["cohort"] for b in blocks], list(ref.COHORTS) * 2)
        self.assertEqual(len(set(b["id"] for b in blocks)), 10)
        ids = [i for b in blocks for i in range(b["start"], b["start"]+b["games"])]
        self.assertEqual(ids, list(range(101, 581)))
        for first, forbidden in [(True, []), (-1, []), (2**32-479, []),
                                  (101, [101]), (101, [580]), (100, [325])]:
            with self.assertRaises(ValueError):
                trial.schedule(first, forbidden)

    def test_absent_not_counted_as_zero_and_no_inferred_bond(self):
        def sample(names):
            return dict(core=names, coreCount=len(names) if names is not None else None,
                        changed=bool(names), lastChanged=False)
        report = totals([sample(None), sample([]), sample(["a", "b"]), sample(list("abcd"))])
        self.assertEqual((report["observed"], report["missing"], report["atLeastTwo"]), (3, 1, 2))
        self.assertEqual(report["counts"], {0: 1, 2: 1, 4: 1})
        self.assertEqual((report["changedAtLayout"], report["changedSinceToken"]), (2, 0))
        self.assertEqual((report["four"], report["active"], report["formed"]), (1, None, None))

    def test_strict_thresholds_and_no_early_pass(self):
        success = dict(matches=480, student=trial.STUDENT, greedy=True,
                       scores=dict(win=dict(base=478, candidate=478),
                                   hcl=dict(bootstrap95=[.001, .05], exactTwoSided=.049)))
        self.assertTrue(audit.decide(success)["passed"])
        for field, bad in [("bootstrap95", None), ("bootstrap95", [-.04, .05]),
                           ("bootstrap95", [0, .04]), ("exactTwoSided", .05)]:
            row = deepcopy(success)
            row["scores"]["hcl"][field] = bad
            self.assertFalse(audit.decide(row)["passed"])
        row = deepcopy(success)
        row["scores"]["win"]["candidate"] -= 1
        self.assertFalse(audit.decide(row)["passed"])
        for change in [dict(greedy=1), dict(matches=479), dict(student="new")]:
            with self.assertRaises(ValueError):
                audit.decide(dict(success, **change))

    def test_pinned_plan_and_complete_raw_inputs(self):
        with TemporaryDirectory() as folder, patch.object(trial, "inputs", return_value={"engine": "test"}):
            root = Path(folder)
            model = root / "candidate"
            model.write_bytes(b"placeholder")
            plan = dict(version=1, offline=True, deviceInputs=0, deployed=False, verifiedLive=False,
                        learner="band_bonus", reference="full", selection=trial.DEV, primary="hcl",
                        engine="test", greedy=True, models=dict(full=ref.EXPECTED[ref.WEIGHTS.name],
                        candidate=audit.digest(model)), rosters=ref.COHORTS, blocks=trial.schedule(100, []),
                        rules=trial.CRITERIA, dumpBoard=True)
            path = root / "frozen.json"
            audit.save(path, plan)
            pin = audit.digest(path)
            with patch.object(trial, "STUDENT", audit.digest(model)):
                for block in plan["blocks"]:
                    for tag in trial.ARMS:
                        dest = root / block["id"] / tag
                        dest.mkdir(parents=True)
                        for name in ("plan.json", "games.json", "boards.jsonl"):
                            (dest / name).write_text("{}")
                self.assertEqual(audit.verify_plan(root, 100, pin), plan)
                for start, key in [(101, pin), (100, "bad")]:
                    with self.assertRaises(ValueError):
                        audit.verify_plan(root, start, key)
                (dest / "boards.jsonl").write_bytes(b"")
                with self.assertRaisesRegex(ValueError, "Incomplete trial"):
                    audit.verify_plan(root, 100, pin)
                path.unlink()
                audit.save(path, dict(plan, rules=dict(trial.CRITERIA, pairedExactBelow=.1)))
                with self.assertRaisesRegex(ValueError, "schedule changed"):
                    audit.verify_plan(root, 100, audit.digest(path))


if __name__ == "__main__":
    unittest.main()
