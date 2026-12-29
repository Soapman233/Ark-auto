from pathlib import Path
import sys
import unittest
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import numpy as np
    import alpha_bond_keep_fit as fit
except ImportError as error:
    if error.name!="numpy":
        raise
    fit=None


@unittest.skipIf(fit is None,"numpy required")
class KeepFit(unittest.TestCase):
    def setUp(self):
        self.step=dict(phase="econ",round=7,left=38,reserve=12,
            options=[dict(kind="end"),dict(kind="sell",uid=3)],
            retention=dict(round=7,origin=3,target=3,index=0,original=1,bond="kjeragShip"),
            roster=dict(style="xiexu",board=[dict(uid=i) for i in range(1,4)],
                        active=["kjeragShip"],deploy=3,cap=6,funds=5,lp=12))

    def test_features_do_not_read_later_choice_or_result(self):
        row=deepcopy(self.step)
        row.update(seed=54,result=dict(win=True),selected=dict(kind="end"),cost=33)
        np.testing.assert_array_equal(fit.features(row),fit.features(self.step))
        row["roster"]["active"]=[]
        with self.assertRaises(ValueError):
            fit.features(row)

    def test_one_vote_per_game_and_no_route_on_missing_signal(self):
        x=fit.features(self.step)
        rows=[dict(seed=i,features=x,hashes=[],targets=np.array([[0,0,1,0],[1,0,0,0],[1,0,1,0]]))
              for i in range(3)]
        with self.assertRaises(ValueError):
            fit.learn(rows+[rows[0]])
        model=fit.learn(rows)
        self.assertFalse(model["deployable"] or model["canClick"])
        self.assertEqual(fit.route(model,x)[0],2)
        self.assertEqual(fit.route(model,None),(0,None))
        model["features"].reverse()
        with self.assertRaises(ValueError):
            fit.route(model,x)


if __name__=="__main__":
    unittest.main()
