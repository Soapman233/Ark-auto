"""Pure Python checks for the optional Rust core-card training campaign."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha040_explore as explore
from alpha040_explore_campaign import campaign
from alpha040_explore_parity import without_durations
from alpha040_explore_ppo import labels
from alpha040_explore_report import summarize, validate_splits
from alpha040_retention import layout_failures, transitions


IDS = {11:1, 111:1, 12:2, 112:2}


def turn(*units, rnd=6, gold=3, room=2, price=2, sales=1):
    f = [0.]*32
    f[1], f[2], f[8], f[9] = gold/20, 5/40, sales/3, room/10
    u = [[1,ident]+[0]*9+[where] for ident,where in units]
    return NS(koff=[0], kc=[7], round=[rnd], toff=[0,len(u)+1],
              tf=[f], ti=[[0]*12]+u,
              ct=[1,1,6,2,7,15,0], cA=[11,12,11,11,11,0,0], cI=[0]*7,
              cd={(0,43):price/max(gold,1),(1,43):price/max(gold,1)}, cp=[(1,2)]*7)


class ExplorationTests(unittest.TestCase):
    def test_temporary_and_last_losses_are_distinct(self):
        seq = [dict(step=i, round=r, joint=bool(j))
               for i,(r,j) in enumerate([(9,1),(9,0),(9,1),(10,0),(14,0)])]
        self.assertEqual([(x["step"],x["recovered"],x["sameRound"]) for x in transitions(seq)],
                         [(0,True,True),(2,False,False)])
        self.assertFalse(transitions(seq[-2:]))

    def test_fallback_is_audited_even_on_a_win(self):
        group = {41:{3:dict(real=dict(win=True,picks=[[9,1,0,None,"b","greedy","apply"]]))}}
        self.assertEqual(layout_failures(group,dict(fallback=1,errors=0)),
                         [dict(seed=41,seat=3,round=9,reason="apply")])
        with self.assertRaises(ValueError):
            layout_failures(group,dict(fallback=0,errors=0))

    def test_new_core_budget_slot_reserve_and_sale_limit(self):
        self.assertEqual(labels(turn(),0,IDS)[:2], [0,0])
        self.assertEqual(labels(turn(rnd=7),0,IDS)[:2], [1,1])
        for args in (dict(gold=1), dict(price=3), dict(room=1), dict(sales=2)):
            self.assertEqual(labels(turn(**args),0,IDS)[:2], [5,5])
        r = turn()
        r.cI[0] = 1
        self.assertEqual(labels(r,0,IDS)[:2], [5,0])

    def test_elite_and_normal_are_one_target(self):
        single = turn((111,2),(42,1))
        self.assertEqual(labels(single,0,IDS), [5,0,2,3,3,4,5])
        duplicate = turn((11,2),(42,1),(111,1))
        self.assertEqual(labels(duplicate,0,IDS), [5,0,5,5,5,5,5])
        self.assertEqual(labels(turn((11,2),(111,2)),0,IDS)[1],5)

    def test_swap_preserves_core_and_rejects_unknown_positions(self):
        self.assertEqual(labels(turn((11,2),(12,1)),0,IDS)[5],5)
        for ptr in ((-1,2),(1,0),(2,1),(1,4)):
            r = turn((11,2),(42,1))
            r.cp[5] = ptr
            self.assertEqual(labels(r,0,IDS)[5],5)
        self.assertEqual(labels(turn((11,1),room=1),0,IDS)[3:5],[5,5])

    def test_special_states_and_no_targets_leave_all_scores_intact(self):
        r = turn((11,2),(42,1))
        self.assertEqual(labels(r,0,{}),[5]*7)
        for rnd in (1,14,15):
            self.assertEqual(labels(turn((11,2),(42,1),rnd=rnd),0,IDS),[5]*7)
        for index,value in ((2,4/40),(15,32/40),(17,.1),(26,1)):
            r = turn((11,2),(42,1))
            r.tf[0][index] = value
            self.assertEqual(labels(r,0,IDS),[5]*7)

    def test_profiles_reject_nonfinite_extra_and_reversed_retention(self):
        ids = {k:name for n,name in enumerate({name for s in explore.styles().values() for name in s["core"]})
               for k in (2*n+1,2*n+2)}
        with patch.object(explore,"core_ids",return_value=ids):
            init = explore.initial("D")
            self.assertEqual(len(explore.profiles("D",init)),3)
            for w in (10,1,float("nan"),float("-inf")):
                invalid = explore.initial("D")
                invalid["meter"][3] = w
                with self.assertRaises(ValueError):
                    explore.profiles("D",invalid)
            with self.assertRaises(ValueError):
                explore.profiles("D",dict(init, extra=[0]*5))

    def test_no_training_leaks_or_unmatched_seats(self):
        arms = dict(base=[7],guide=[7],trial=[7])
        self.assertEqual(validate_splits([2],arms,{4}),{2,4,7})
        for conflict in (dict(arms,guide=[9]), dict(arms,trial=[]), dict(base=[7],trial=[7])):
            with self.assertRaises(ValueError):
                validate_splits([2],conflict,set())
        for seed in (2,7):
            with self.assertRaises(ValueError):
                validate_splits([2],arms,{seed})
        with self.assertRaises(ValueError):
            validate_splits([7],arms,set())

    def test_missing_round_is_not_zero_and_duration_is_only_exclusion(self):
        sample = [dict(peak=3,size=3,buys=1,bond=False,last=None),
                  dict(peak=2,size=3,buys=2,bond=True,last=2)]
        self.assertEqual(summarize(sample),dict(seats=2,buyChoices=3,anyCore=2,two=2,full=1,
                                               visible14=1,two14=1,full14=0,finalMainBond=1))
        self.assertEqual(without_durations([dict(ms=7,a=dict(ms=3,score=1),seed=4)]),
                         [dict(a=dict(score=1),seed=4)])

    def test_parallel_preview_has_separate_pilot_and_three_controls(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"next"
            out = io.StringIO()
            with redirect_stdout(out):
                campaign(path,0,preview=True)
            result = json.loads(out.getvalue())
            self.assertFalse(path.exists())
            self.assertEqual(result["simulations"], 288)
            self.assertEqual(result["testOpenings"], 64)
            self.assertFalse(result["deployed"])
            seen = set(range(result["pilotSeed"],result["pilotSeed"]+3))
            for group in result["groups"].values():
                for key in ("train","test"):
                    a,n = group[key]
                    seeds = set(range(a,a+n))
                    self.assertTrue(seeds.isdisjoint(seen))
                    seen.update(seeds)
            with self.assertRaises(FileExistsError):
                campaign(Path(tmp),0)


if __name__ == "__main__":
    unittest.main()
