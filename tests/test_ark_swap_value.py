"""Synthetic R13 trajectories. No game data, model weights or devices."""
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from ark_policy import Evidence
import ark_swap_value as value


class RosterValue(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        for file,fmt,values in (("round.i16","4h",[12,13,13,14]),("kc.i32","4i",[1,2,3,1]),
                                ("ct.u8","7B",[14,1,2,15,15,15,1]),("lg.f32","7f",[1,2,8,1,5,3,1])):
            (self.path/file).write_bytes(struct.pack("<"+fmt,*values))
        rows=[]
        for i in range(4):
            row=[0.]*144
            row[134]=i-1
            row[143]=float(i==1)
            rows.extend(row)
        (self.path/"ly.f16").write_bytes(struct.pack("<576e",*rows))
        self.state=value.extract(self.path)
        keys=list(value.vector(self.state,2))
        weights=[[0.,0.,float(k=="score")] for k in keys]
        self.model=dict(version=value.VERSION,outputs=value.OUTPUTS,keys=keys,weights=weights,
                        folds=[weights]*5,offline=True,deployed=False,rule=value.RULE,beneficialSeeds=3)
        self.gates=dict(own=True,remaining=30.,reserve=8.,sale_free=True,no_core_loss=True,
                        observation=Evidence(.97,8.,True))

    def test_signed_inputs_and_truncated_future(self):
        s=self.state
        self.assertEqual((s["expected"],s["step"],s["count"]),(1,2,3))
        self.assertTrue(all(x==0 for x in value.vector(s,1).values()))
        self.assertEqual(value.vector(s,0)["score"],-value.vector(s,2)["score"])
        (self.path/"round.i16").write_bytes(struct.pack("<3h",12,13,13))
        self.assertEqual(value.extract(self.path),s)
        self.assertEqual(value.choose(self.model,s)["alternative"],2)

    def test_main_or_entry_risk_vetoes_improvement(self):
        i=self.model["keys"].index("score")
        for j in (0,1):
            self.model["weights"][i][j]=-1.
            self.assertEqual(value.choose(self.model,self.state)["alternative"],1)
            self.model["weights"][i][j]=0.
        self.model["beneficialSeeds"]=2
        self.assertEqual(value.choose(self.model,self.state)["alternative"],1)

    def test_missing_evidence_never_authorizes_any_action(self):
        for fields in (dict(no_core_loss=False),dict(sale_free=None),dict(remaining=16),
                       dict(observation=Evidence(.93,5,True)),dict(observation=Evidence(.98,1,False))):
            self.assertEqual(value.advise(None,None,**{**self.gates,**fields}),"hold")
        self.assertEqual(value.advise(self.model,self.state,**self.gates),"review")
        self.assertEqual(value.advise(None,None,**{**self.gates,"own":False}),"stop")

    def test_no_first_seat_choice_and_bad_actions(self):
        (self.path/"round.i16").write_bytes(struct.pack("<4h",12,13,1,13))
        self.assertIsNone(value.extract(self.path))
        (self.path/"round.i16").write_bytes(struct.pack("<4h",12,13,13,14))
        (self.path/"ct.u8").write_bytes(bytes([14,1,2,15,14,15,1]))
        with self.assertRaises(ValueError):
            value.extract(self.path)


if __name__=="__main__":
    unittest.main()
