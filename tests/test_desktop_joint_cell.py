"""Cross-check the native detail pairs and the two changed facing observations."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(BUNDLE/"tools"),str(ROOT/"tools")]
import desktop_joint_cell as check


class CellTests(unittest.TestCase):
    def test_historical_reconciliation(self):
        data=check.check_archive()
        self.assertEqual((data["count"],data["explicitIdMatches"],data["facingDisagreements"]),(21,21,2))
        self.assertEqual(data["scansElided"],0)
        self.assertEqual([len(x["cells"]) for x in data["rounds"]],[6,7,8])
        cells=[(r["round"],c) for r in data["rounds"] for c in r["cells"]]
        self.assertTrue(all(c["sourceImageMissing"] and c["directReadRequired"] for _,c in cells))
        changed=[(rnd,c["tile"],c["priorFacing"],c["currentRead"],c["priorRoundSwipes"]) for rnd,c in cells if c["issues"]]
        self.assertEqual(changed,[(6,[12,5],"RIGHT","UP",["RIGHT"]),(7,[12,5],"UP","RIGHT",[])])

    def test_missing_incompatible_or_changed_tile(self):
        old={(12,5):("b","RIGHT")}
        detail={(12,5):dict(id="b",elapsedMs=808,noPickImage=True)}
        with self.assertRaises(ValueError):
            check.compare(old,{},detail,{})
        with self.assertRaises(ValueError):
            check.compare(old,{(12,5):("x","RIGHT")},detail,{})
        with self.assertRaises(ValueError):
            check.compare(old,{(12,4):("b","RIGHT")},detail,{})
        detail[(12,5)]["id"]="x"
        changed=check.compare(old,{(12,5):("x",None)},detail,{(12,5):["UP"]})[0]
        self.assertEqual(changed["issues"],["identityChanged","unknownFacing","priorSwipeMismatch"])
        self.assertTrue(changed["directReadRequired"])

    def test_wrong_task_duplicate_and_ambiguous_inspections(self):
        point=(680,221)
        click=dict(name=check.PICK,action_id=10,box=[*point,1,1],detail=dict(point=list(point)))
        read=dict(name=check.READ,action_id=11)
        p=(1,4,click,{},True)
        r=(1.5,4,read,dict(id="one",candidateIds=["one"]),True)
        cells={point:(12,5)}
        self.assertEqual(check.inspections([p,r],cells)[(12,5)]["id"],"one")
        for records in ([p],[r,p],[p,r,p,r],[p,(1.5,6,*r[2:])],[p,(9,*r[1:])],
                        [p,(*r[:3],dict(id="one",candidateIds=["one","two"]), True)]):
            with self.assertRaises(ValueError):
                check.inspections(records,cells)

    def test_incomplete_swipe_never_credited(self):
        actions=[(2+i*.2,dict(action_id=7+i,action=op,name=name,detail=detail))
                 for i,(op,name,detail) in enumerate(zip(("TouchMove","TouchUp","Swipe"),check.MOTION,
                  (dict(point=[636,232]),{},dict(begin=[639,211],end=[[821,211]]))))]
        grid={(636,232):(12,5)}
        self.assertEqual(check.swipes(actions,grid)[(12,5)],["RIGHT"])
        for broken in (actions[1:],actions[:1]+actions[2:]):
            with self.assertRaises(ValueError):
                check.swipes(broken,grid)
        faulty=deepcopy(actions)
        faulty[-1][1]["detail"]["end"]=[[821,411]]
        with self.assertRaises(ValueError):
            check.swipes(faulty,grid)

    def test_negative_frame_controls(self):
        data=check.adverse_frames()
        self.assertFalse(data["stageValidated"])
        a,b=data["samples"]
        self.assertFalse(a["occupied"])
        self.assertEqual(b["predictedDirection"],"RIGHT")
        self.assertLess(b["directionScore"],.8)
        self.assertFalse(a["validOpening"] or b["validOpening"])


if __name__=="__main__":
    unittest.main()
