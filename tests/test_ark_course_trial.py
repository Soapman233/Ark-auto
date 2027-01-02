"""Synthetic tests for training separation, frozen decisions and paired accounting."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"tools"), str(HERE)]
import ark_course_groups as groups
import ark_course_score as score
import ark_course_trial as trial
from test_ark_equal_experiment import model as strong, vector
from test_ark_equal_risk import proposal


def sample():
    x = vector()
    x[groups.INPUTS.index("bondDelta")] = 1.
    return [dict(seed=i, cohort=g, x=x, effects=dict(hidden=1, main=0, last=0), refresh=False)
            for i, g in enumerate(groups.GROUPS*12)]


def result(won, clean=True):
    return dict(win=True, hid=True, hcl=won, proof=dict(verifiedPayment=clean),
                actions=["buy"], last=1, cores14=2)


def transaction():
    batch = sample()
    x, q = batch[0]["x"], dict(proposal(), gold=9)
    choices = trial.recommend(dict(q, seed=13, cohort="yan", block=4), x, (strong(), groups.train(batch)))
    task = dict(seed=13, cohort="yan", status="replay", answers=choices, offer=q, x=x)
    row = dict(seed=13, cohort="yan", win=True, hid=True, hcl=False, original=result(False), changed=result(True))
    return task, row


class CourseTrial(unittest.TestCase):
    def test_held_out_rows_neither_seen_nor_duplicated(self):
        data = sample()
        held = data[0]["cohort"]
        expected = groups.train(data, held)
        for r in data:
            if r["cohort"] == held:
                del r["effects"], r["x"]
        self.assertEqual(groups.train(data, held), expected)
        with self.assertRaises(ValueError):
            groups.train(data + [data[0]], held)
        with self.assertRaises(ValueError):
            groups.train([r for r in data if r["cohort"] != held])

    def test_require_support_and_valid_team_votes(self):
        data = sample()
        self.assertIsNone(groups.value(dict(n=29)))
        self.assertIsNone(groups.value(dict(n=30, gain=2, loss=0, main=0, last=0, refresh=2)))
        x, model = data[0]["x"], groups.train(data)
        gate = groups.course.budget(dict(proposal(), gold=9), x, "adb")
        self.assertTrue(groups.pooled(model, x, gate)["change"])
        model["votes"]["yan"]["excluded"] = []
        with self.assertRaises(ValueError):
            groups.pooled(model, x, gate)
        with self.assertRaises(ValueError):
            groups.bucket([float("nan")]*len(x))

    def test_vetoes_and_prospective_reserve_do_not_consult_second_move(self):
        task, _ = transaction()
        for key in ("weak", "sale", "late", "pc"):
            ok, arms = score.picks(task, key, False)
            self.assertFalse(ok or any(arms.values()))
        self.assertTrue(score.picks(task, "adb", False)[1]["pooled"])
        self.assertFalse(score.picks(task, "adb", True)[1]["pooled"])
        self.assertTrue(score.picks(task, "long", True)[1]["pooled"])

    def test_balanced_reservation_cannot_overlap_development_or_independent_games(self):
        inventory = dict(blockedStartCount=[[50, 2]], blockedUnique=2)
        rows = trial.schedule(inventory, [(100, 4)])
        self.assertEqual(len(rows), trial.SIZE)
        for team in groups.GROUPS:
            self.assertEqual(sum(t["cohort"] == team for t in rows), trial.SIZE//len(groups.GROUPS))
        for start in (49, trial.FIRST-1, trial.FIRST+trial.SIZE-1):
            with self.assertRaises(ValueError):
                trial.schedule(inventory, [(start, 2)])

    def test_buy_and_refresh_count_the_same_opening_once(self):
        task, row = transaction()
        second = dict(seed=14, cohort="yan", status="absent")
        keep = dict(seed=14, cohort="yan", win=True, hid=True, hcl=True)
        result_set = score.evaluate([task, second], [dict(row, refresh=result(False)), keep], "adb")
        a = result_set["arms"]["pooled"]
        self.assertEqual((result_set["openings"], a["buy"]["hcl"], a["final"]["hcl"]), (2, 2, 1))
        self.assertEqual(a["tracedOnly"]["traced"], 1)
        self.assertEqual(a["buyVsOriginal"]["gain"], [13])
        self.assertEqual(a["vsBuy"]["loss"], [13])
        self.assertEqual(a["vsOriginal"]["p"], 1.)
        self.assertFalse(score.criteria(result_set["arms"])["beatsOriginal"])

    def test_no_rewind_or_promotion_for_conflict_or_equivalent_rule(self):
        task, row = transaction()
        row["changed"] = result(True, False)
        arms = score.evaluate([task], [row], "adb")["arms"]
        self.assertEqual(arms["pooled"]["conflicts"], [13])
        checks = score.criteria(arms)
        self.assertTrue(checks["beatsOriginal"])
        self.assertFalse(checks["beatsBond"] or checks["cleanProtocol"])
        with self.assertRaises(ValueError):
            score.evaluate([task], [dict(row, refresh=result(True))], "adb")
        with self.assertRaises(ValueError):
            score.evaluate([task, task], [row, row], "adb")
        with self.assertRaises(ValueError):
            score.evaluate([task], [dict(row, original=result(True))], "adb")


if __name__ == "__main__":
    unittest.main()
