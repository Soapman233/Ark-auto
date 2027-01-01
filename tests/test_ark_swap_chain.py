"""Pure encoding checks for the two-step R13 training index."""
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_swap_chain as chain
import ark_swap_stop_fit as stop


class Sequence(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p=Path(tmp.name)
        for name,fmt,values in (
                ("round.i16","5h",[12,13,13,13,14]),("kc.i32","5i",[1,3,2,2,1]),
                ("ct.u8","9B",[1,15,15,15,15,15,15,15,14]),("a.i16","5h",[0,2,1,0,0]),
                ("lg.f32","9f",[0.,4.,3.,2.,-1.,2.,1.,1.,0.])):
            (self.p/name).write_bytes(struct.pack("<"+fmt,*values))

    def test_two_choices_have_different_local_action_indices(self):
        first,next_,done=chain.swaps(self.p)
        self.assertEqual(chain.label(first),(1,0,2))
        self.assertEqual(chain.label(next_),(2,1,1))
        self.assertEqual(chain.label(done),(3,0,0))

    def test_stop_excludes_subsequent_choices(self):
        (self.p/"a.i16").write_bytes(struct.pack("<5h",0,2,0,1,0))
        self.assertEqual([chain.label(a) for a in chain.swaps(self.p)],[(1,0,2),(2,1,0)])

    def test_prior_seat_boundary(self):
        (self.p/"round.i16").write_bytes(struct.pack("<5h",12,13,1,13,14))
        self.assertEqual([chain.label(a) for a in chain.swaps(self.p)],[(1,0,2)])

    def test_second_features_do_not_need_chosen_action_or_future(self):
        mark=dict(chain.swaps(self.p)[1],alternative=0)
        (self.p/"a.i16").unlink()
        rows=[0.]*144*5
        rows[3*144+142:4*144]=[1.,1.]
        rows[4*144+142]=1.
        self.p.joinpath("ly.f16").write_bytes(struct.pack("<720e",*rows))
        x=stop.features(self.p,mark)
        self.assertGreater(x["logit"],0)
        self.assertEqual(x["stay"],-chain.fit.policy.asinh(1))
        with self.assertRaises(ValueError):
            stop.features(self.p,dict(mark,expected=0))
        rows[3*144+142]=0.
        self.p.joinpath("ly.f16").write_bytes(struct.pack("<720e",*rows))
        with self.assertRaises(ValueError):
            stop.features(self.p,mark)

    def test_missing_board_and_unplayed_hidden_do_not_imply_zero(self):
        before=dict(win=True,hid=False,hcl=False,damage=None,count=None,exchanges=1)
        after=dict(win=True,hid=True,hcl=True,damage=.8,count=3,exchanges=2)
        self.assertEqual(stop.delta(before,after),[0,1,1,None,None,1])
        with self.assertRaises(ValueError):
            stop.delta(before,dict(after,exchanges=3))

    def test_repeated_paths_weight_one_opening(self):
        def row(v):
            return dict(y=[v,v,v,None,None,1])
        effects=stop.effects([dict(rows=[row(1),row(1)]),dict(rows=[row(-1)])])
        self.assertEqual(effects["hidden"]["openingMean"],0)
        self.assertEqual(effects["hidden"]["higher"],2)
        self.assertIsNone(effects["cores"]["openingMedian"])

    def test_bad_rows(self):
        for name,fmt,values in (
                ("ct.u8","9B",[1,15,15,15,15,14,15,15,14]),
                ("a.i16","5h",[0,2,2,0,0]),
                ("lg.f32","9f",[0.,4.,3.,2.,float("nan"),2.,1.,1.,0.])):
            path=self.p/name
            old=path.read_bytes()
            path.write_bytes(struct.pack("<"+fmt,*values))
            with self.assertRaises(ValueError):
                chain.swaps(self.p)
            path.write_bytes(old)


if __name__=="__main__":
    unittest.main()
