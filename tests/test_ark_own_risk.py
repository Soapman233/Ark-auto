"""Synthetic loss triage tests. No model files or simulator required."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_own_experiment as exp
import ark_own_risk as risk


class RiskTests(unittest.TestCase):
    def setUp(self):
        n = len(risk.NAMES_UNDIRECTED)
        self.model = dict(version=risk.VERSION, inputs=list(risk.NAMES_UNDIRECTED),
                          n=120, misses=8, penalty=risk.PENALTY, offline=True,
                          deviceInputs=0, deployed=False, weights=[0.]*(n+1), threshold=.4,
                          means=[0.]*n, scales=[1.]*n)
        self.board = [[1,"10,5",None,"chess","chess_char_5_26_a",None]]
        self.w = risk.Window(own=True,current=True,conflict=False,pending_sale=False,needs_sale=False,
                             confidence=.95,remaining_ms=33001,age_ms=100,reserve_ms=26000,
                             execute_ms=3900,preview_ms=3000,peers_complete=True)

    def test_timing_and_sales_veto(self):
        def decision(**kwargs):
            return risk.schedule(self.model,self.board,replace(self.w,**kwargs))
        self.assertEqual(decision(),"preview")
        self.assertEqual(decision(peers_complete=None),"missing-peers")
        for arg in (dict(remaining_ms=33000),dict(pending_sale=True),dict(needs_sale=None),
                    dict(pending_sale=0),dict(needs_sale=True),dict(execute_ms=4500)):
            self.assertEqual(decision(**arg),"hold")
        for arg in (dict(confidence=.949),dict(confidence=float("nan")),dict(confidence=1.1),
                    dict(current=None),dict(conflict=True),dict(own=False),dict(own=1),dict(age_ms=1000),
                    dict(preview_ms=3001),dict(remaining_ms=None),dict(reserve_ms=25999),
                    dict(execute_ms=0),dict(age_ms=False),dict(remaining_ms=215001)):
            self.assertEqual(decision(**arg),"recheck")
        self.model["threshold"] = .5
        self.assertEqual(decision(),"hold")

    def test_invalid_model_and_board(self):
        for patch in (dict(version="old"),dict(n=True),dict(deployed=True),dict(offline=False),
                      dict(deviceInputs=False),dict(penalty=0),dict(weights=[1.]),dict(inputs=[]),
                      dict(means=[float("nan")]*len(risk.NAMES_UNDIRECTED)),dict(threshold=None)):
            self.assertEqual(risk.schedule(dict(self.model,**patch),self.board,self.w),"recheck")
        self.assertEqual(risk.schedule(self.model,[],self.w),"recheck")

    def test_ties_have_no_seed_order(self):
        self.assertEqual(exp.allocate([0.,1.,1.,2.],2),[0.,.5,.5,1.])
        self.assertEqual(exp.allocate([1.,1.],0),[0.,0.])
        self.assertRaises(ValueError,exp.allocate,[1.],2)
        self.assertEqual(exp.distance(Counter("AAB"),Counter("ABC")),1)
        self.assertEqual(exp.distance(Counter("AAA"),Counter("ABC")),2)
        self.assertEqual(exp.distance(Counter("ABC"),Counter("BA")),1)
        self.assertEqual(sum(exp.quotas([dict(group=g) for g in exp.GROUPS]*7).values()),7)

    def test_labels_and_group_not_predictors(self):
        data = [dict(seed=i,group="a",board=self.board,token=False,loss=bool(i%2)) for i in range(6)]
        pred = exp.assess(self.model,data,3)
        other = [dict(r,loss=not r["loss"],group="b",options=[1,2,3]) for r in data[::-1]]
        self.assertEqual(exp.assess(self.model,other,3),pred)
        self.assertEqual([r["rank"] for r in pred.values()],[.5]*6)
        summary = exp.summarize(data,pred,{i:i==0 for i in range(6)})
        self.assertEqual(summary["estimateBrier"],.25)
        self.assertEqual(summary["rank"]["losses"],1.5)
        self.assertEqual(summary["rank"]["recorded"],.5)
        self.assertEqual(summary["fixed"]["budget"],6)


if __name__=="__main__":
    unittest.main()
