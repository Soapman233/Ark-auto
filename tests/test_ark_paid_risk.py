"""Synthetic checks only. No training archive or NumPy is required."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_paid_risk as risk


def event():
    slot = dict(price=3, sold=False, kind="chess")
    shop = dict(slots=[slot], upgradePrice=5, refreshPrice=1)
    seat = dict(bandId="band_bonus", shop=shop, funds=6, lp=9, deployCap=7, deployCount=5)
    state = dict(config=dict(modeId=risk.rank.ABYSS), self=seat)
    return dict(round=5, fixture=dict(state=state, priorLp=12), proposal="buy",
                action=dict(kind="buy", idx=0), original=dict(kind="refresh"))


def constant(score):
    return dict(keys=[], mean=[], scale=[], weights=[score], threshold=risk.rank.THRESHOLD)


def model():
    return dict(method=risk.METHOD, threshold=risk.rank.THRESHOLD, fields=list(risk.FIELDS),
                riskSigns=[-1, 1], benefit=constant(.2), risk=constant(-.3))


class PaidRiskTests(unittest.TestCase):
    def test_before_action_only(self):
        e = event()
        expected = dict(round=5., lp=9., priorPrepDrop=3., missing=2., cashReserve=3., extraSpend=2.)
        self.assertEqual(risk.feature("a", e), expected)
        for location in (e, e["fixture"], e["fixture"]["state"]["self"]):
            for key in ("selected", "receipt", "win", "leaks", "life", "adopted", "future"):
                location[key] = object()
        self.assertEqual(risk.feature("b", e), expected)
        for kind, extra in (("level", -2.), ("end", 3.), ("buy", 0.)):
            e["original"] = dict(kind=kind, idx=0)
            self.assertEqual(risk.feature("a", e)["extraSpend"], extra)
        e["fixture"]["priorLp"] = None
        with self.assertRaises(ValueError):
            risk.feature("a", e)
        e["round"] = 1
        self.assertEqual(risk.feature("a", e)["priorPrepDrop"], 0.)

    def test_reject_invalid_quote_or_mode(self):
        for mutation in (dict(price=0), dict(price=7), dict(price=True), dict(kind="item"), dict(sold=True)):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                e = event()
                e["fixture"]["state"]["self"]["shop"]["slots"][0].update(mutation)
                risk.feature("a", e)
        for mutation in (dict(idx=-1), dict(idx=True), dict(idx=1), dict(kind="offer")):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                e = event()
                e["action"].update(mutation)
                risk.feature("a", e)
        e = event()
        e["fixture"]["state"]["config"]["modeId"] = risk.rank.STANDARD
        with self.assertRaises(ValueError):
            risk.feature("a", e)

    def test_buy_branch_and_only_registered_split(self):
        with patch.object(risk.audit, "paired_input", return_value=None) as audit:
            with self.assertRaises(ValueError):
                risk.build(dict(split="other"))
            audit.assert_not_called()
            outcome = dict(win=False, hiddenReached=False, hidden=False, formed=False, alive=True,
                           life=7, lpLost=1, leaks=1, passed=3, events=[])
            pair = dict(split=risk.SPLIT, style="a", seed=1, base=outcome,
                        guided=dict(buy=outcome, offer=object()))
            row = risk.build(pair)
            audit.assert_called_once_with(pair, risk.rank.ABYSS, risk.feature, branch="buy")
            self.assertIsNone(row["x"])
            pair["guided"]["buy"] = dict(outcome, leaks=2)
            with self.assertRaises(ValueError):
                risk.build(pair)

    def test_harm_separate_from_benefit(self):
        base = dict(win=True, hiddenReached=True, hidden=True, alive=True, life=10, lpLost=1, leaks=2, utility=1.)
        self.assertEqual(risk.targets(base, base), dict(harm=[], risk=-1, benefit=0.))
        for key in (*risk.LOSSES, "life", "lpLost", "leaks"):
            changed = False if key in risk.LOSSES else base[key] + (-1 if key == "life" else 1)
            alt = dict(base, utility=1.5, **{key: changed})
            self.assertEqual(risk.targets(base, alt), dict(harm=[key], risk=1, benefit=.5))

    def test_guard_requires_two_signs_positive_benefit_and_negative_risk(self):
        x = risk.feature("a", event())
        self.assertFalse(risk.predict(risk.fit([]), x)["guarded"])
        self.assertTrue(risk.predict(model(), x)["guarded"])
        self.assertFalse(risk.predict(model(), None)["guarded"])
        for edit in (dict(riskSigns=[]), dict(riskSigns=[-1]), dict(riskSigns=[1]),
                     dict(risk=constant(0)), dict(risk=constant(.1)),
                     dict(benefit=constant(risk.rank.THRESHOLD)), dict(benefit=None)):
            self.assertFalse(risk.predict(dict(model(), **edit), x)["guarded"])
        for bad in (dict(x, future=0), dict(x, lp=True), dict(x, lp=float("nan"))):
            with self.assertRaises(ValueError):
                risk.predict(model(), bad)
        with self.assertRaises(ValueError):
            risk.predict(dict(model(), threshold=0), x)

    def test_whole_style_isolation_and_no_numpy_required(self):
        rows = [dict(seed=i, style=str(i), risk=(-1)**i, benefit=i,
                     x=dict(risk.feature("a", event()), lp=i)) for i in range(1, 5)]
        # Capture both fit inputs for each fold. No numerical solver is required.
        with patch.object(risk.rank, "fit", return_value=constant(-.1)) as fit:
            predictions = list(risk.leave_one_out(rows))
            self.assertEqual(fit.call_count, 8)
            for i, p in enumerate(predictions):
                fold = rows[:i] + rows[i+1:]
                self.assertEqual(p["trainN"], 3)
                for j, key in enumerate(("risk", "benefit")):
                    actual = fit.call_args_list[i*2+j].args[0]
                    self.assertEqual(actual, [(r["x"], r[key]) for r in fold])
        for key in ("seed", "style"):
            repeated = deepcopy(rows)
            repeated[0][key] = repeated[1][key]
            with self.assertRaises(ValueError):
                list(risk.leave_one_out(repeated))

    def test_counts_keep_no_op_openings(self):
        base = dict.fromkeys(risk.METRICS, 0)
        alt = dict(base, win=1, alive=1)
        rows = [dict(seed=1, style="a", x=None, base=base, buy=base, risk=-1),
                dict(seed=2, style="b", x=risk.feature("b", event()), base=base, buy=alt, risk=1)]
        preds = [dict(seed=1, style="a", riskScore=None, reference=False, guarded=False),
                 dict(seed=2, style="b", riskScore=.2, reference=True, guarded=False)]
        out = risk.summarize(rows, preds)
        self.assertEqual((out["n"], out["eligible"], out["confusion"]["tp"]), (2, 1, 1))
        for name, arm in out["arms"].items():
            self.assertEqual(arm["n"], 2)
            self.assertEqual(arm["adverseSwitches"], int(name in ("reference", "buy")))
            self.assertIsNone(arm["reverseProfit"])
        with self.assertRaises(ValueError):
            risk.summarize(rows, preds[::-1])

    def test_changed_registration_is_rejected_before_opening_pairs(self):
        # Use an in-memory file, with a valid JSON body but a different allocation digest.
        with patch.object(Path, "resolve", lambda p: p), patch.object(Path, "read_bytes", return_value=b"{}"):
            with self.assertRaisesRegex(ValueError, "training file changed"):
                risk._read(Path("synthetic.json"), risk.REGISTRATION)

    def test_reference_covers_predictions_as_well_as_model(self):
        fake = dict(model={"score": 1}, oof={"prediction": 0})
        expected = {k: risk.fingerprint(v) for k, v in fake.items()}
        with patch.object(risk, "reproduce", return_value=fake), patch.object(risk, "EXPECTED", expected):
            self.assertTrue(risk.check()["oofMatched"])
            fake["oof"]["prediction"] = 1
            with self.assertRaisesRegex(ValueError, "oof differs"):
                risk.check()


if __name__ == "__main__":
    unittest.main()
