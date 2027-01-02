"""Synthetic bindings for confirmed boards and training-only advice."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_move_policy import model
from test_ark_personal import board, move
import ark_move_experiment as experiment


class Incremental(unittest.TestCase):
    def setUp(self):
        self.base = board()
        self.choices = [self.base,move(self.base)]
        self.stage = "act3autochess_m06"

    def test_unobserved_change_of_holdings_invalidates_the_known_formation(self):
        st = dict(round=15,band="band_bonus",seed=43,stage=self.stage,hand=[dict(k="token",o=2)])
        data = dict(q=dict(st=st),a=dict(board=self.base,links=[[1,2]]))
        def encode(d):
            return json.dumps(d).encode()
        raw = encode(data)
        pin = sha256(raw).hexdigest()
        r = dict(seed=43,stage=self.stage,boards=self.choices)
        self.assertEqual(experiment.confirmed_frame(raw,pin,r),data)
        for variation in (dict(stage="act3autochess_m02"),dict(seed=44),dict(boards=[self.choices[1]])):
            with self.assertRaises(ValueError):
                experiment.confirmed_frame(raw,pin,dict(r,**variation))
        for what in ("links","hand"):
            other = deepcopy(data)
            (other["a"] if what=="links" else other["q"]["st"])[what] = []
            with self.assertRaises(ValueError):
                experiment.confirmed_frame(encode(other),pin,r)

    def test_protect_held_summon_and_active_link_only_in_safe_arms(self):
        for links,owners in (([[1,2]],[]),([],[2])):
            info = experiment.select(model(),self.choices,self.stage,links,owners)
            self.assertEqual(info["allowed"],[])
            self.assertEqual(info["action"],dict(gated=0,right=0,tight=0,low=0,raw=1))

    def test_subset_decision_maps_back_to_original_operator(self):
        first = deepcopy(self.base)
        first[0][1] = "10,4"
        info = experiment.select(model(),[self.base,first,self.choices[1]],self.stage,[[99,2]],[])
        self.assertEqual(info["allowed"],[2])
        self.assertEqual(info["detail"]["gated"]["index"],1)
        self.assertEqual(info["action"]["gated"],2)
        self.assertEqual(info["action"]["raw"],1)


if __name__=="__main__":
    unittest.main()
