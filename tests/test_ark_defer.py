"""Synthetic one-step tests. No model, simulator, NumPy or device needed."""
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_defer as defer
import ark_defer_audit as review


def source(zone=1):
    cells = [(0,0,0,8,1)+(0,)*7,(1,17)+(0,)*9+(zone,)]
    return (cells,[],[0,2,1,2,9,8],[(-1,-1),(1,-1),(-1,-1),(2,-1),(-1,-1),(-1,-1)],
            [0,17,20,21,0,0],[4.,8.,4.,6.,7.,1.],[],None)


def sold(uid=9,rnd=8):
    act = json.dumps(dict(kind="sell",uid=uid))
    a = dict(round=rnd,act=act,ok=True,sold=5,cards=[[uid,17,1]])
    return a,dict(a,sold=6,cards=[])


class DeferTests(unittest.TestCase):
    def test_order_excludes_other_sales_and_commands(self):
        data = source()
        self.assertEqual(defer.alternative(data,17,8),dict(expected=1,alternative=0,count=6,kind="end"))
        data[5][5] = 5.5
        self.assertEqual(defer.alternative(data,17,8)["kind"],"equip")
        data[5][2] = 5.5
        self.assertEqual(defer.alternative(data,17,8)["alternative"],2)

    def test_greedy_only_and_bound_board_source(self):
        for column,index,value in ((2,0,1),(2,2,0),(2,1,8),(3,1,(1,1)),(3,1,(0,-1)),
                                   (4,1,18),(5,1,1.),(5,4,float("nan"))):
            data = source()
            data[column][index] = value
            with self.assertRaises(ValueError):
                defer.alternative(data,17,8)
        duplicate = source()
        duplicate[0].append(duplicate[0][1])
        for data,rnd in ((duplicate,8),(source(2),8),(source(3),8),(source(),9)):
            with self.assertRaises(ValueError):
                defer.alternative(data,17,rnd)

    def test_uid_not_code_and_no_delayed_trigger(self):
        self.assertTrue(defer.same_sale(sold(),9,17,8))
        self.assertFalse(defer.same_sale(sold(12),9,17,8))
        self.assertFalse(defer.same_sale(sold(9,9),9,17,8))
        a,b = sold()
        for invalid in (dict(b,ok=False),dict(b,sold=5),dict(b,cards=a["cards"])):
            with self.assertRaises(ValueError):
                defer.same_sale((a,invalid),9,17,8)

    def test_resale_timing_ends_at_r14(self):
        m = dict(step=32,round=8,uid=9,code=17)
        self.assertIsNone(review.resale({31:sold(),33:sold(10),50:sold(9,15)},m))
        self.assertEqual(review.resale({33:sold()},m),dict(step=33,round=8,gap=1,sameRound=True))
        self.assertEqual(review.resale({44:sold(9,9)},m),dict(step=44,round=9,gap=12,sameRound=False))
        with self.assertRaises(ValueError):
            review.resale({34:sold(),44:sold(9,9)},m)

    def test_missing_round_is_unknown_and_family_is_not_same_copy(self):
        self.assertIsNone(review.position(dict(reached=False),9))
        state = dict(reached=True,uid=dict(end=[[11,17,1],[9,17,2]]))
        self.assertEqual(review.position(state,9),2)
        self.assertEqual(review.position(state,12),0)

    def test_no_forged_or_unbound_receipt(self):
        prior,_ = sold()
        control = dict(step=32,round=8,uid=9,code=17,expected=1,alternative=0,count=6)
        mark = dict(control,kind="end")
        op = json.dumps(dict(kind="end"))
        before = dict(prior,act=op)
        event = dict(control,original=prior["act"],appliedChoice=op,ns=1000)
        review.check_replacement(event,mark,prior,(before,before))
        for e,a,b in ((dict(event,uid=10),before,before),(event,dict(before,sold=0),before),
                      (event,before,dict(before,ok=False)),(dict(event,original=op),before,before)):
            with self.assertRaises(ValueError):
                review.check_replacement(e,mark,prior,(a,b))


if __name__=="__main__":
    unittest.main()
