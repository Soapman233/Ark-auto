"""Synthetic Maa lifecycle data. Never connect to any device."""
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
from test_desktop_supply_audit import MODE, sample
from desktop_supply_native import collect_supply, valid_supply, SUPPLY_NODES


def rows_for(slot=2):
    draft, handoff, prep = sample()
    item = draft["state"]["match"]["sp"]["cards"][slot]["id"]
    x, y = 220 + slot%3*308, 120 + slot//3*267
    draft["command"]["slot"] = draft["alphaArk"]["action"]["idx"] = slot
    draft["action"] = f"card{slot}"
    draft["result"].update(slot=slot, cardId=item, pickBox=[x+98,y+38,80,25],
                           confirmBox=[x+66,y+220,121,31])
    follow = handoff["result"]
    follow.update(slot=slot, cardId=item)
    follow["observedRack"] = follow["priorRack"][:4] + [item]
    return [dict(decision="starting battle", round=10, t=draft["t"]-4),
            draft, handoff, prep, dict(decision="starting battle", round=11, t=draft["t"]+5)]


def fixture(slot=2):
    rows = rows_for(slot)
    result = rows[1]["result"]
    native = []
    names = ["Desktop.SupplyWait","Desktop.SupplyRead",*result["steps"]]
    for i, name in enumerate(names):
        task = 14 if i < 2 else 17
        fields = dict(name=name, action_id=i+1)
        start = dict(**fields, task_id=task, reco_id=i+20, parent=dict(kind="node",id=i+40))
        done = dict(**fields, task_id=task, reco_id=i+20, node_id=i+40, completed=True)
        action = dict(**fields, action="DoNothing", box=[0,0,0,0], detail={}, success=True)
        delay, post = 0, 0
        if i in (3,4):
            box = result["pickBox" if i==3 else "confirmBox"]
            action.update(action="Click" if i==3 else "LongPress", box=list(box),
                          detail=dict(point=[box[0]+30,box[1]+16]))
            if i==4:
                action["detail"]["duration"] = 200
            delay, post = (.07,.325) if i==3 else (.23,.25)
        t = rows[1]["t"] - 3 + (0,.2,.5,1.2,2.2,2.75)[i]
        native.extend([(t, dict(start,_life="start")), (t+delay,dict(action,_life="action")),
                       (t+delay+post, dict(done,_life="done"))])
    return rows, native


def lines(native, pid=810):
    for ts, event in native:
        stamp = datetime.fromtimestamp(ts,timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        raw = dict(event)
        kind = raw.pop("_life")
        prefix = f"[{stamp}][INF][Px{pid}]"
        if kind=="action":
            prefix += "[MaaNS::ActionNS::Actuator::run_action] [result="
        elif kind=="start":
            prefix += "[msg=Node.Action.Starting] [details="
        else:
            prefix += " PipelineTask node done [result="
        suffix = f" [task_id_={raw.pop('task_id')}]" if kind=="done" else ""
        yield (prefix+json.dumps(raw,separators=(",",":"))+"]"+suffix+" \n").encode()


class NativeTests(unittest.TestCase):
    def test_two_tasks_all_slots_and_split_logs(self):
        from desktop_joint_audit import native_events
        for slot in range(6):
            with self.subTest(slot=slot), TemporaryDirectory() as folder:
                rows, events = fixture(slot)
                data = list(lines(events))
                logs = Path(folder)
                with gzip.open(logs/"maafw.old.log.gz","wb") as stream:
                    stream.writelines(data[:10])
                (logs/"maafw.log").write_bytes(b"".join(data[10:]+list(lines(events,pid=811))))
                found, errors = [], set()
                self.assertEqual(native_events(logs,810,timezone.utc,"pc",errors,supply=found), ([],[]))
                self.assertEqual(errors, set())
                self.assertEqual(len(found),18)
                self.assertEqual({e[1]["name"] for e in found}, SUPPLY_NODES | {"Draft.Submitted"})
                self.assertTrue(valid_supply(rows,found,"pc",MODE))
                self.assertFalse(valid_supply(rows,found,"adb",MODE))

    def test_old_and_unrelated_terminals_do_not_claim_the_supply_task(self):
        rows, events = fixture()
        other = deepcopy(events[-3:])
        for _, e in other:
            e.update(action_id=71)
            if "task_id" in e: e.update(task_id=72)
        self.assertTrue(valid_supply([],other,"adb",MODE))
        self.assertTrue(valid_supply(rows,events+other,"pc",MODE))
        self.assertFalse(valid_supply(rows,events[:-3]+other,"pc",MODE))
        self.assertFalse(valid_supply([],events,"pc",MODE))
        self.assertFalse(valid_supply(rows,[],"pc",MODE))
        draft = deepcopy(rows[1])
        draft["result"] = dict(steps=["Supply.Select","Supply.ClickSlot","Draft.Submitted"])
        draft["state"]["match"]["sp"]["cards"] = draft["state"]["match"]["sp"]["cards"][:3]
        self.assertTrue(valid_supply([draft],other,"pc",MODE))

    def test_absent_duplicate_cross_task_or_reordered_events(self):
        rows, events = fixture()
        for i in range(len(events)):
            with self.subTest(index=i):
                self.assertFalse(valid_supply(rows,events[:i]+events[i+1:],"pc",MODE))
                self.assertFalse(valid_supply(rows,events+[events[i]],"pc",MODE))
        for idx, change in ((0,dict(task_id=0)),(2,dict(completed=False)),(5,dict(task_id=17)),
                            (7,dict(success=False)), (9,dict(parent=dict(kind="node",id=33))),
                            (10,dict(action="LongPress")), (12,dict(reco_id=17)),
                            (13,dict(action="Click")), (14,dict(task_id=19)),
                            (16,dict(name="Desktop.SupplyRead")), (17,dict(action_id=99))):
            bad = deepcopy(events)
            bad[idx][1].update(change)
            self.assertFalse(valid_supply(rows,bad,"pc",MODE))
        for idx, diff in ((9,.2),(11,-.25),(13,-.17),(15,.40)):
            bad = deepcopy(events)
            bad[idx] = bad[idx][0]+diff,bad[idx][1]
            self.assertFalse(valid_supply(rows,bad,"pc",MODE))
        late = [(t+.9 if i>=9 else t,e) for i,(t,e) in enumerate(events)]
        self.assertFalse(valid_supply(rows,late,"pc",MODE))

    def test_must_hit_the_recorded_and_correct_cell(self):
        for slot in range(6):
            for wrong in ("card", "confirm", "point", "duration", "bounds", "outside", "solo",
                          "proof", "boolean", "clock", "before", "after", "impossible", "isolated"):
                with self.subTest(slot=slot, wrong=wrong):
                    rows, native = fixture(slot)
                    pick, confirm = native[10][1], native[13][1]
                    result = rows[1]["result"]
                    if wrong=="card": pick["box"][1]+=1
                    if wrong=="confirm": confirm["box"][1]+=1
                    if wrong=="point": confirm["detail"]["point"][0]=confirm["box"][0]+confirm["box"][2]
                    if wrong=="duration": confirm["detail"]["duration"]=199
                    if wrong=="bounds": result["pickBox"][1]=pick["box"][1]=110
                    if wrong=="outside":
                        result["confirmBox"][0]+=308
                        confirm["box"][0]+=308
                        confirm["detail"]["point"][0]+=308
                    if wrong=="solo":
                        result["confirmBox"]=confirm["box"]=[584,464,141,43]
                        confirm["detail"]["point"]=[659,483]
                    if wrong=="proof": del result["pickBox"]
                    if wrong=="boolean": pick["detail"]["point"][0]=True
                    if wrong=="clock": result["supplyTiming"]["checks"][0]["leftMs"]+=1
                    if wrong=="before": rows[0]["t"]+=3
                    if wrong=="after": rows[-1]["t"]-=6
                    if wrong=="impossible": rows[1]["t"]-=1
                    if wrong=="isolated": rows=rows[1:-1]
                    self.assertFalse(valid_supply(rows,native,"pc",MODE))

    def test_malformed_supply_log_is_diagnostic(self):
        errors, out = set(), []
        collect_supply(out,b"::run_action] [result={Desktop.SupplyPick]",timezone.utc,errors)
        self.assertEqual(errors, {"supplyChain"})
        self.assertFalse(out)


if __name__=="__main__":
    unittest.main()
