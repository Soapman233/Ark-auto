"""Offline tactic window and cross-record validation. No controllers."""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"),str(APP/".runtime/ark-full/ArkHarness"),str(ROOT/"tests")]
import desktop_tactic_clock as clock
import desktop_draft as draft
import desktop_joint_audit as audit
import test_desktop_joint_audit as support


class Clock(unittest.TestCase):
    def test_anchor_cannot_move_between_clicks_or_before_receipt(self):
        for field in ("first", "deadline", "checked_at"):
            with self.subTest(field=field):
                w=clock.Window()
                w.check(draft.READ,10,10,10.25)
                w.check(draft.PICK,9,11,11.25)
                setattr(w,field,getattr(w,field)+.125)
                with self.assertRaisesRegex(RuntimeError,"起点"):
                    w.check(draft.CONFIRM,8,12,12.25)
                self.assertEqual(len(w.checks),2)
        w=clock.Window()
        for step,t in zip(clock.STEPS,(10,11,12)):
            w.check(step,20-t,t,t+.25)
        w.first+=1
        with self.assertRaisesRegex(RuntimeError,"起点"):
            w.receipt(support.MULTI,9)

    def test_lost_checks_cannot_restart_a_consumed_window(self):
        w=clock.Window()
        w.check(draft.READ,8,10,10.25)
        w.check(draft.PICK,7,11,11.25)
        w.checks.clear()
        with self.assertRaisesRegex(RuntimeError,"起点"):
            w.check(draft.READ,30,20,20.25)
        self.assertEqual(w.first,10)
        self.assertEqual(w.deadline,18)

    def test_frozen_display_does_not_validate_a_later_gesture(self):
        w=clock.Window()
        w.check(draft.READ,30,100,100.1)
        with self.assertRaisesRegex(RuntimeError,"停滞"):
            w.check(draft.PICK,30,115,115.1)
        self.assertEqual(len(w.checks),1)
        w.check(draft.PICK,15,115,115.1)
        w.check(draft.CONFIRM,14,116,116.1)
        proof=w.receipt(support.MULTI,9)
        self.assertTrue(clock.valid_clock(proof,support.MULTI,9))
        for item in proof["checks"][1:]:
            item["seconds"]=30
        self.assertFalse(clock.valid_clock(proof,support.MULTI,9))

    def test_late_pick_and_confirm_rejected(self):
        for first, pick, confirm in ((3,0,0),(7,5.2,0),(7,1,5.1)):
            w=clock.Window()
            with self.assertRaisesRegex(RuntimeError,"余时不足"):
                for step,t in zip(clock.STEPS,[0,pick,confirm]):
                    w.check(step,first,100+t,100+t+.01)

    def test_order_rewind_types_and_nonfinite(self):
        w=clock.Window()
        w.check(draft.READ,8,10,10.1255)
        for step,n,t in ((draft.READ,8,11),(draft.CONFIRM,7,11),(draft.PICK,9,11),(draft.PICK,7,10.1254),
                         (draft.PICK,True,11),(draft.PICK,None,11),(draft.PICK,7,float("nan"))):
            with self.assertRaises(RuntimeError):
                w.check(step,n,t,11)
        with self.assertRaises(RuntimeError):
            w.receipt(support.MULTI,9)
        self.assertEqual(len(w.checks),1)

    def test_receipt_scoped_and_deadline_can_only_shorten(self):
        w=clock.Window()
        for step,n,t in zip(clock.STEPS,(10,7,7),(20,21,22)):
            w.check(step,n,t,t+.25)
        good=w.receipt(support.MULTI,9)
        self.assertEqual([c["leftMs"] for c in good["checks"]],[9750,6750,5750])
        self.assertTrue(clock.valid_clock(good,support.MULTI,9))
        self.assertFalse(clock.valid_clock(good,support.MULTI,8))
        self.assertFalse(clock.valid_clock(good,"mode_multi_funny",9))
        for patch in (dict(seconds=8),dict(leftMs=6750),dict(observedMs=100),dict(checkedMs=True)):
            item=deepcopy(good)
            item["checks"][2].update(patch)
            self.assertFalse(clock.valid_clock(item,support.MULTI,9))

    def test_geometry_and_ocr_agree(self):
        import numpy as np
        def render(value,color):
            image=np.zeros((720,1280,3),dtype=np.uint8)
            for anchor,digit in zip((1133,1165),divmod(value,10)):
                for (x,y),b in zip(clock._POINTS,clock._PATTERNS[digit]):
                    if b=="1":
                        image[y-1:y+2,anchor+x-1:anchor+x+2]=color
            return image
        for color in ((14,89,235),(169,236,8)):
            for n in range(31):
                f=NS(image=render(n,color),rows=Mock(return_value=[NS(text=f"{n:02d}",score=.96)]))
                self.assertEqual(clock.seconds(f),n)
        f.image=render(7,(14,89,235))
        for rows in ([],[NS(text="08",score=.999)],[NS(text="07",score=.89)],[NS(text="07",score=.99)]*2):
            f.rows.return_value=rows
            self.assertIsNone(clock.seconds(f))
        for value in ((169,236,8),(255,255,255)):
            im=render(7,(14,89,235))
            im[47:50,1146:1149]=value
            self.assertIsNone(clock.digits(im))
        self.assertIsNone(clock.digits(im[1:]))

    def test_changed_binding_stops_before_next_page(self):
        live=draft.JointDraftMixin()
        live.a,live.row=NS(multi=True),dict(commandId="id")
        live.state=NS(game=0,mode_id=support.MULTI,round=9,reconnecting=False)
        live.io_phase_entry=Mock()
        live._joint_submitted=live._tactic_attempt=(0,9)
        live._tactic_pending=(0,support.MULTI,9,"id",5,"X")
        live._draft_binding=("Tactic.Select","select-tactic",4,"X",9)
        with self.assertRaisesRegex(RuntimeError,"记录不符"):
            live.io_draft_phase("Draft.MultiPhase")
        live.io_phase_entry.assert_not_called()


def fixture():
    w=clock.Window()
    for step,t in zip(clock.STEPS,(0,.25,.75)):
        w.check(step,7,100+t,100+t+.1)
    rec=dict(slot=5,cardId="f",round=9,submitted=True,before=dict(screen="tacticSelection",round=9),
             steps=[*audit.TACTIC_NODES[1:],"Draft.Submitted"],tacticTiming=w.receipt(support.MULTI,9))
    cards=[dict(idx=i,kind="tactic",id=letter,soldOut=i<3) for i,letter in enumerate("abcdef")]
    rec["card"]=deepcopy(cards[5])
    state=dict(config=dict(modeId=support.MULTI),self=dict(bandId="band_bonus"),
               match=dict(stageId="map",round=9,spRound=True,sp=dict(cards=cards)))
    row=dict(mode="auto",screen="card",round=9,commandId="t9",command=dict(name="card",slot=5),
             decision="tactic draft",action="card5",result=rec,state=state,
             alphaArk=dict(ok=True,count=3,action=dict(kind="card",idx=5)))
    handoff=dict(mode="auto",decision="tactic handoff",screen="preparation",round=9,
                 result=dict(modeId=support.MULTI,slot=5,cardId="f",sourceCommandId="t9",entrySeconds=23,readSeconds=22))
    start=support.START+840
    actions=[]
    for i,(name,elapsed) in enumerate(zip(audit.TACTIC_NODES,(0,.1,.25,.75))):
        x,y=(966,441) if i==2 else (935,617)
        actions.append((start+elapsed,dict(name=name,action_id=900+i,success=True,
             action="Click" if i>=2 else "DoNothing",box=[x,y,7,7],detail=dict(point=[x+1,y+1]))))
    rows=[dict(t=start-42,decision="starting battle",round=8),dict(row,t=start+1),
          dict(handoff,t=start+3),dict(t=start+58,decision="starting battle",round=9)]
    return rows,actions


class Chain(unittest.TestCase):
    def test_mismatch_incomplete_or_repeated_events(self):
        def accepted(rows,events):
            return audit._tactic_chain(rows,events,support.MULTI,"band_bonus",{"map"})
        self.assertTrue(accepted(*fixture()))
        for change in (
            lambda r,e:r[1]["result"]["tacticTiming"]["checks"][1].update(leftMs=7000),
            lambda r,e:r[1]["result"]["card"].update(id="other"),
            lambda r,e:r[1]["state"]["match"]["sp"]["cards"][5].update(soldOut=True),
            lambda r,e:r[1]["alphaArk"]["action"].update(idx=4),
            lambda r,e:r[2]["result"].update(sourceCommandId="foreign"),
            lambda r,e:r[2]["result"].update(readSeconds=None),
            lambda r,e:r[2]["result"].update(readSeconds=25),
            lambda r,e:r.insert(2,dict(decision="reconnect")),
            lambda r,e:r.pop(2), lambda r,e:e.pop(), lambda r,e:e.extend(e),
            lambda r,e:e[3][1].update(action_id=902),
            lambda r,e:e[3][1].update(action_id=899),
            lambda r,e:e.__setitem__(3,(e[2][0]+.101,e[3][1])),
            lambda r,e:e[2][1].update(success=False),
            lambda r,e:e[3][1]["detail"].update(point=[220,340]),
            lambda r,e:e[3][1].update(box=[172,307,100,24])):
            rows,events=fixture()
            change(rows,events)
            self.assertFalse(accepted(rows,events))

    def test_session_counts_native_log_and_worker(self):
        with TemporaryDirectory() as path:
            s=support.AuditTests().with_ready_identity(support.Session(path,scan=False),"v0.5.6")
            s.status.update(tacticPicks=1,tacticHandoffs=1)
            rows,events=fixture()
            i=next(i for i,r in enumerate(s.rows) if r.get("round")==9)
            s.rows[i:i]=rows[1:3]
            self.assertIn("tacticChain",s.run()["flags"])
            with (s.base/"maa/maafw.log").open("a",encoding="utf8") as f:
                for stamp,detail in events:
                    iso=datetime.fromtimestamp(stamp,support.ZONE).isoformat(" ",timespec="milliseconds")
                    f.write(f"[{iso}][INF][Px42][TaskBase::run_action] [result="+json.dumps(detail)+"]\n")
            report=audit.audit_session(s.path)
            self.assertTrue(report["accepted"],report["flags"])
            self.assertEqual((report["tacticPicks"], report["tacticHandoffs"]),(1,1))
            s.status["tacticPicks"]=0
            (s.path/"status.json").write_text(json.dumps(s.status),encoding="utf8")
            self.assertIn("tacticCounts",audit.audit_session(s.path)["flags"])
            path=s.path/"worker.log"
            path.write_text(path.read_text(encoding="utf8").replace("tactic handoff","bad"),encoding="utf8")
            self.assertIn("workerMismatch",audit.audit_session(s.path)["flags"])


if __name__ == "__main__":
    unittest.main()
