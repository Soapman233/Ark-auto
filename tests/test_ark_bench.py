"""Synthetic same-card withdrawal, fitting boundaries, time budget and receipt checks."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/"tools")]
from test_ark_reoffer import hand
import ark_bench_point as point
import ark_bench_policy as policy
import ark_bench_experiment as trial
from ark_bench_audit import delivery


class Bench(unittest.TestCase):
    def setUp(self):
        d = self.data = hand()
        d[0][5] = (*d[0][5][:-1],1)
        for items,v in zip(d[2:7],(7,d[3][3],21,1.,0)):
            items.append(v)
        self.cores = {21:(21,22),22:(21,22)}
        self.q = point.select(10,d,self.cores)
        self.x = self.q["x"]
        self.value = dict(support=4,prob=dict(dict.fromkeys(policy.HEADS,0.),gain=.5))

    def test_same_deployed_last_copy(self):
        self.assertEqual((self.q["expected"],self.q["alternative"]),(3,5))
        self.assertEqual(policy.state(self.x)["field"],2)
        for k,j,v in ((3,5,(4,-1)),(2,5,3),(0,5,(*self.data[0][5][:-1],2)),
                      (0,1,(1,22,*self.data[0][1][2:]))):
            d = deepcopy(self.data)
            d[k][j] = v
            self.assertIsNone(point.select(10,d,self.cores))
        self.data[4][5] = 22
        with self.assertRaises(ValueError):
            point.select(10,self.data,self.cores)

    def test_uid_receipt_and_slots(self):
        a = dict(act='{"kind":"bench","uid":123}',round=8,room=1,gold=8,cards=[[123,21,1],[90,5,1]],
                 overflow=False,offers=0,sold=1)
        b = dict(a,ok=True,room=0,cards=[[123,21,2],[90,5,1]])
        self.assertEqual(delivery(self.q,123,a,b,True),0)
        self.assertEqual(delivery(self.q,123,a,dict(b,room=1),True),1)
        for bad in (dict(ok=1),dict(room=-1),dict(round=9),dict(overflow=True),dict(offers=1),
                    dict(cards=a["cards"]),dict(cards=[[124,21,2],[90,5,1]]),dict(gold=9),dict(sold=2)):
            with self.assertRaises(ValueError):
                delivery(self.q,123,a,dict(b,**bad),True)
        a["act"] = '{"kind":"sell","uid":123}'
        self.assertEqual(delivery(self.q,123,a,dict(b,room=1,gold=9,sold=2,cards=[[90,5,1]]),False),0)

    def test_no_positive_evidence_no_intervention(self):
        x = self.x
        net = dict(**policy.FLAGS,held="yan",version=policy.VERSION,rule=policy.RULE,
                   features=list(point.FEATURES),n=10,mean=x,scale=[1]*len(x),
                   heads={k:dict(count=0,weights=None) for k in policy.HEADS})
        net["heads"]["rapid"] = dict(count=4,weights=[0]*(len(x)+1))
        result = policy.predict(net,x,"yan")
        self.assertEqual((result["prob"]["rapid"],result["prob"]["gain"],result["support"]),(.5,0,0))
        self.assertFalse(policy.choose(x,result,policy.scenario())["change"])
        with self.assertRaises(ValueError):
            policy.predict(net,x)
        with self.assertRaises(ValueError):
            policy.predict(dict(net,deployed=True),x,"yan")
        with self.assertRaises(ValueError):
            policy.predict(net,[*x,1],"yan")

    def test_reject_unsafe_synthetic_inputs(self):
        for device in ("pc","adb"):
            view = policy.scenario(device)
            def choose(**overrides):
                return policy.choose(self.x,self.value,dict(view,**overrides))
            ok = choose()
            self.assertTrue(ok["change"])
            self.assertEqual(ok["deviceInputs"],0)
            for k in policy.SCORES:
                self.assertFalse(choose(scores=dict(view["scores"],**{k:.94}))["feasible"])
            for edit in (dict(left=ok["needMs"]),dict(lastCopy=False),dict(sameUid=False),dict(sameFrame=False),
                         dict(stopped=True),dict(overflow=True),dict(offers=True),dict(slot=False),
                         dict(synthetic=False),dict(reconciled=False),dict(canReady=False)):
                self.assertFalse(choose(**edit)["feasible"])
            self.assertFalse(policy.choose(self.x,dict(self.value,support=2),view)["change"])
            for bad in (dict(rapid=.5),dict(loss=.49)):
                pred = dict(self.value,prob=dict(self.value["prob"],**bad))
                self.assertFalse(policy.choose(self.x,pred,view)["change"])

    def test_labels_and_full_denominator(self):
        c = dict(seed=10,win=True,hid=True,hcl=True,cohort="yan")
        a = dict(c,delayToSale=0,current=dict(uid=False,onBoard=False),final=dict(uid=False),actions=15)
        b = dict(a,delayToSale=2,hcl=False,actions=17)
        row = dict(seed=10,cohort="yan",original=a,bench=b,veto=False,fallback=dict(bench=0,original=0))
        self.assertTrue(policy.labels(row)["rapid"])
        self.assertTrue(policy.labels(row)["loss"])
        for delay in (None,3):
            self.assertFalse(policy.labels(dict(row,bench=dict(b,delayToSale=delay)))["rapid"])
        books = [c,dict(c,seed=11)]
        pred = dict(seed=10,choices=dict(dict.fromkeys(trial.ARMS,False),bench=True))
        results = trial.summarize(books,[row],[pred])
        self.assertEqual((results["original"]["hcl"],results["bench"]["hcl"],results["bench"]["losses"]),(2,1,1))
        for invalid in ([c,c],[dict(c,hcl=False)]):
            with self.assertRaises(ValueError):
                trial.summarize(invalid,[row],[pred])
        with self.assertRaises(ValueError):
            trial.summarize(books,[row],[pred,pred])
