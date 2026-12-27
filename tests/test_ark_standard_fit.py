"""Small public fixtures for the standard-mode first paid change experiment."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_ark_purchase_features as cards
import ark_standard_fit as fit


class StandardFit(unittest.TestCase):
    def setUp(self):
        fixture=cards.PurchaseTests()
        fixture.setUp()
        self.pre=fixture.standard_case()
        self.data=dict(styles=fixture.styles,catalog=fixture.raw)
        self.x=fit.features(fit.STYLE,self.pre,**self.data)
        self.arm=dict(win=True,alive=True,formed=False,passed=14,hidden=None,hiddenReached=None,
                      lpLost=0,leaks=3,life=22)

    def test_only_pre_action_fields_are_allowed(self):
        self.assertEqual(tuple(self.x),fit.FIELDS)
        self.assertEqual(self.x["extraSpend"],0)
        self.assertEqual(self.x["cashReserve"],3)
        self.assertIsNone(fit.features(fit.STYLE,None))
        for style,row in (("vision",self.pre),(fit.STYLE,dict(self.pre,seed=4)),
                          (fit.STYLE,dict(self.pre,result="victory"))):
            with self.assertRaises(ValueError):
                fit.features(style,row,**self.data)
        self.pre.update(round=9,boss=False)
        self.pre["fixture"]["state"]["match"]["round"]=9
        with self.assertRaises(ValueError):
            fit.features(fit.STYLE,self.pre,**self.data)

    def test_formation_gain_cannot_cancel_a_loss_signal(self):
        alt=dict(self.arm,formed=True,leaks=4)
        trial=fit.paired(5,self.x,self.arm,alt)
        self.assertEqual(trial["harm"],["leaks"])
        self.assertEqual(trial["risk"],1)
        self.assertEqual(trial["benefit"],.125)
        with self.assertRaises(ValueError):
            fit.paired(5,None,self.arm,alt)
        with self.assertRaises(ValueError):
            fit.paired(5,self.x,self.arm,dict(self.arm,hidden=False))

    def test_duplicate_seed_and_empty_fold(self):
        row=fit.paired(1,None,self.arm,self.arm)
        with self.assertRaises(ValueError):
            fit.out_of_fold([row,row])
        model=fit.fit([row])
        self.assertEqual(model["n"],0)
        self.assertFalse(fit.predict(model,self.x)["guarded"])
        self.assertFalse(fit.out_of_fold([row])[0]["eligible"])
        with self.assertRaises(ValueError):
            fit.fit([dict(row,x=dict(self.x,lifeAfter=0))])

    def test_gate_needs_both_classes_and_positive_margin(self):
        def reg(score):
            return dict(keys=[],weights=[score],mean=[],scale=[])
        model=dict(benefit=reg(.06),risk=None,riskSigns=[-1],threshold=.05)
        self.assertTrue(fit.predict(model,self.x)["reference"])
        self.assertFalse(fit.predict(model,self.x)["guarded"])
        model.update(risk=reg(-.01),riskSigns=[-1,1])
        self.assertTrue(fit.predict(model,self.x)["guarded"])
        for changes in (dict(risk=reg(0)),dict(benefit=reg(.05))):
            self.assertFalse(fit.predict(dict(model,**changes),self.x)["guarded"])
        with self.assertRaises(ValueError):
            fit.predict(dict(model,threshold=.03),self.x)
        with self.assertRaises(ValueError):
            fit.predict(model,dict(self.x,lp=float("inf")))


if __name__=="__main__":
    unittest.main()
