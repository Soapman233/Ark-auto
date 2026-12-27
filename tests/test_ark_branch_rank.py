"""Only synthetic pairs. Does not load game resources, archives or devices."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_branch_rank as rank


def pair(seed=1):
    s=dict(config=dict(modeId=rank.STANDARD),match=dict(round=4),
           self=dict(bandId="band_bonus",funds=4,shop=dict(slots=[dict(id="x",price=2,sold=False)])))
    e=dict(round=4,decision=1,proposal="buy",boss=False,name="test",original=dict(kind="refresh"),
           action=dict(kind="buy",idx=0),eligible=True,required=24.1,fixture=dict(state=s,left=45))
    def branch(guided):
        x = deepcopy(e)
        x.update(adopted=guided,selected=x["action" if guided else "original"])
        cost=2 if guided else 1
        x["receipt"]=dict(source="C.apply",ok=True,action=x["selected"],round=4,decision=1,
                          slot=dict(id="x",soldBefore=False,price=2) if guided else None,
                          fundsBefore=4,fundsAfter=4-cost,delta=-cost)
        return dict(events=[x],passed=14,win=True,alive=True,formed=False,hidden=None)
    return dict(mode=rank.STANDARD,seed=seed,style=f"style{seed}",band="band_bonus",replayOk=True,
                base=branch(False),guided=branch(True),replay=branch(False))


def extract(style,event):
    return {"cash":float(event["fixture"]["state"]["self"]["funds"])}


class RecordTests(unittest.TestCase):
    def test_only_first_common_pre_action_is_available(self):
        p = pair()
        seen=[]
        def watch(style,event):
            seen.append(set(event))
            return extract(style,event)
        first=rank.paired_input(p,rank.STANDARD,watch)
        p["guided"].update(win=False,alive=False,passed=7)
        self.assertEqual(rank.paired_input(p,rank.STANDARD,watch),first)
        self.assertEqual(len(seen),2)
        self.assertFalse(seen[0].intersection({"decision","selected","receipt","adopted","seed","win"}))

    def test_invalid_receipts_or_timing_rejected(self):
        for change in (lambda e:e["receipt"].update(round=3),lambda e:e["receipt"].update(decision=5),
                       lambda e:e["receipt"].update(ok=False),lambda e:e["receipt"].update(delta=0),
                       lambda e:e["receipt"]["slot"].update(id="other"),lambda e:e.update(adopted=False),
                       lambda e:e["fixture"].update(left=20),lambda e:e["fixture"].update(left=41)):
            p=pair()
            change(p["guided"]["events"][0])
            with self.assertRaises(ValueError):
                rank.paired_input(p,rank.STANDARD,extract)

    def test_no_alternative_requires_identical_replay(self):
        p=pair()
        for k in ("base","guided","replay"):
            p[k]["events"].clear()
        self.assertIsNone(rank.paired_input(p,rank.STANDARD,extract))
        p["guided"]["formed"]=True
        with self.assertRaises(ValueError):
            rank.paired_input(p,rank.STANDARD,extract)

    def test_hidden_not_applicable_and_group_boundaries(self):
        p=pair()
        self.assertEqual(rank.utility(p["base"],rank.STANDARD),1.375)
        with self.assertRaises(ValueError):
            rank.utility(dict(p["base"],hidden=False),rank.STANDARD)
        with self.assertRaises(ValueError):
            rank.utility(p["base"],rank.ABYSS)
        for q in (pair(),dict(pair(2),style=p["style"])):
            with self.assertRaises(ValueError):
                rank.evaluate([p,q],rank.STANDARD,extract)


class FitTests(unittest.TestCase):
    def test_flat_targets_and_held_out_labels(self):
        rows=[pair(i) for i in range(3)]
        preds,weights=rank.evaluate(rows,rank.STANDARD,extract)
        self.assertIsNone(weights)
        self.assertFalse(any(p["adopted"] for p in preds))
        rows[0]["guided"].update(formed=True)
        preds,weights=rank.evaluate(rows,rank.STANDARD,extract)
        self.assertIsNotNone(weights)
        self.assertIsNone(preds[0]["value"])
        self.assertAlmostEqual(preds[1]["value"],.125/7)
        self.assertAlmostEqual(rank.score(weights,{"cash":4.}),.125/8)

    def test_ridge_prefers_the_corresponding_side(self):
        data=[({"x":1.},1.),({"x":-1.},-1.),(None,0.)]
        weights=rank.fit(data)
        self.assertAlmostEqual(rank.score(weights,{"x":1.}),2/7)
        self.assertAlmostEqual(rank.score(weights,{"x":-1.}),-2/7)
        self.assertIsNone(rank.score(weights,None))


if __name__=="__main__":
    unittest.main()
