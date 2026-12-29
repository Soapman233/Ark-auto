import sys
from pathlib import Path
import unittest
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import alpha_bond_router as router
except ImportError as e:
    if e.name!="numpy":
        raise
    router=None


@unittest.skipIf(router is None,"numpy required")
class Routing(unittest.TestCase):
    def setUp(self):
        self.step=dict(phase="econ",round=4,left=45,reserve=12,field=0,
            options=[dict(kind="refresh")],scores=[1.0],
            proposal=dict(kind="buy",bond="kjeragShip",price=3,held=2,on=2),
            roster=dict(style="xiexu",counts=dict(siracusaShip=1),board=[dict(name="角峰")],
                        deploy=3,cap=8,level=2,funds=6,lp=20))

    def test_first_observation_ignores_outcomes(self):
        row=self.step
        x=router.features(row)
        trial=dict(trace=[dict(proposal=None),row],seed=1,opening=2)
        altered=deepcopy(trial)
        altered["trace"][-1].update(selected={},bondAction={},result=True)
        altered["trace"].append({})
        i,y=router.first(altered)
        self.assertEqual(i,1)
        self.assertEqual(y.tolist(),x.tolist())
        self.assertEqual(router.pair(trial,altered).tolist(),x.tolist())
        altered["trace"][1]["roster"]["funds"]=5
        with self.assertRaises(ValueError):
            router.pair(trial,altered)

    def test_main_or_survival_regression_veto(self):
        x=router.features(self.step)
        for label,expected in [([1,0,0,0],True),([1,1,-1,1],False),([0,1,1,1],False),
                               ([-1,0,0,1],False),([0,0,0,0],False)]:
            model=router.fit([x,x],[label,label])
            self.assertFalse(model["canClick"] or model["deployable"])
            self.assertEqual(router.route(model,x)[0],expected)
            self.assertEqual(router.route(model,None),(False,None))

    def test_refuse_cross_mode_and_incomplete_pairs(self):
        trial=dict(trace=[],result=dict(win=False),seed=1,opening=2)
        for bad in (dict(trial,seed=2),dict(trial,result=dict(win=True))):
            with self.assertRaises(ValueError):
                router.pair(trial,bad)
        self.step["roster"]["style"]="other"
        with self.assertRaises(ValueError):
            router.features(self.step)


if __name__=="__main__":
    unittest.main()
