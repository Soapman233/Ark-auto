"""One failed Ready job must never authorize retries or count as a receipt."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest

APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(APP/"tools"))
from desktop_ready_failure import Attempt, ONCE, CLICK, CONFIRM, observe, matches

MODE = "mode_multi_abyss"


def job(*tail, mode=MODE):
    a = Attempt(0, 1, mode)
    a.enter(1, mode)
    a.started = True
    names = ["Battle.ReadyBattle","Scene.Navigate","Scene.PrepAccess",ONCE,*tail]
    nodes, records = [], []
    for i, name in enumerate(names):
        click = name in (CLICK, CONFIRM)
        nodes.append(NS(name=name, completed=True, recognition=NS(reco_id=10+i),
                        action=NS(action_id=20+i, success=True, action="Click" if click else "DoNothing")))
        if click:
            records.append(dict(taskId=7, actionId=20+i, recognitionId=10+i))
    a.dispatch = NS(task=7, error=None, records=records, presses=len(records))
    a.result = NS(nodes=nodes, finished=lambda name:names[-1]==name)
    return a


class ReadyFailureTests(unittest.TestCase):
    def test_abort_requires_complete_noop_path(self):
        a = job("Desktop.ReadyAborted")
        self.assertEqual(a.failure()["input"], "not_sent")
        a.result.nodes.pop(-2)
        self.assertEqual(a.failure()["stage"], "aborted")
        a.result.nodes[-1].action.success = 1
        self.assertEqual(a.failure()["input"], "unknown")
        for tail in ([], ["Scene.Other","Desktop.ReadyAborted"], [CONFIRM], [CLICK,CLICK],
                     [CLICK,"Battle.ResumeReady"], ["Desktop.ReadyAborted","Desktop.ReadyAborted"]):
            self.assertEqual(job(*tail).failure()["input"], "unknown")

    def test_failed_terminal_can_have_sent_inputs(self):
        for tail, stage in [([CLICK], "click"), ([CLICK,CONFIRM], "confirm")]:
            self.assertEqual(job(*tail).failure(),dict(game=0, round=1, mode=MODE, input="sent", stage=stage))

    def test_partial_or_mixed_native_actions_never_prove_input(self):
        for mutate in (lambda a:setattr(a.dispatch,"error","stale"),
                       lambda a:a.dispatch.records.pop(),
                       lambda a:a.dispatch.records[-1].update(taskId=6),
                       lambda a:a.dispatch.records[-1].update(recognitionId=True),
                       lambda a:setattr(a.result.nodes[-1].action, "success", 1),
                       lambda a:setattr(a.result.nodes[-1].action, "action", "DoNothing"),
                       lambda a:setattr(a.result.nodes[2].action, "action", "Click"),
                       lambda a:setattr(a.result.nodes[-1], "completed", False),
                       lambda a:setattr(a,"result",None),
                       lambda a:setattr(a,"dispatch",None)):
            a = job(CLICK,CONFIRM)
            mutate(a)
            self.assertEqual(a.failure()["input"],"unknown")
        for k,v,field,attr in (("actionId",24,"action","action_id"), ("recognitionId",14,"recognition","reco_id")):
            a = job(CLICK,CONFIRM)
            a.dispatch.records[-1][k] = v
            setattr(getattr(a.result.nodes[-1],field),attr,v)
            self.assertEqual(a.failure()["input"],"unknown")

    def test_no_job_or_reentrant_call(self):
        a = Attempt(0,1,MODE)
        self.assertEqual(a.failure()["input"],"unknown")
        a.enter(1,MODE)
        self.assertEqual(a.failure()["stage"],"before_task")
        a.enter(1,MODE)
        self.assertEqual(a.failure()["input"],"unknown")

    def test_failure_bindings_and_supersession(self):
        f = job(CLICK).failure()
        doc = dict(mode="joint",modeId=MODE)
        row = dict(decision="ready unverified",round=1,readyFailure=f)
        for change in (dict(game=False),dict(game=-1),dict(round=True),dict(mode="mode_multi_funny"),
                       dict(stage="aborted"),dict(unrelated=True)):
            changed = dict(f,**change)
            self.assertFalse(matches(changed,0,1,MODE))
            observe(doc, dict(row,readyFailure=changed))
            self.assertNotIn("readyInterruption",doc)
        for next_row in (dict(decision="prep",round=1),dict(decision="stop",round=2),
                         dict(decision="deployment unverified",round=1,readyRequested=True,readyInput="unknown")):
            observe(doc,row)
            self.assertEqual(doc["readyInterruption"],f)
            observe(doc,next_row)
            self.assertNotIn("readyInterruption",doc)

    def test_interrupted_click_survives_all_joint_modes_only(self):
        from desktop_worker import Report
        import json
        for mode in ("mode_multi_funny", "mode_multi_normal", "mode_multi_hard", "mode_multi_abyss"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                r = Report(Path(d),dict(mode="joint", modeId=mode, session="offline", device="pc"))
                f = job(CLICK,mode=mode).failure()
                self.assertTrue(matches(f,0,1,mode))
                self.assertEqual((f["input"],f["stage"]), ("sent","click"))
                r.observe(dict(decision="ready unverified",round=1,readyFailure=f))
                r.observe(dict(decision="stop"))
                doc = json.loads((Path(d)/"status.json").read_bytes())
                self.assertEqual(doc["readyInterruption"],f)
                self.assertEqual(doc["unverifiedReady"],1)
                self.assertFalse(doc.get("readyRounds"))
        for other in ("mode_multi_other","mode_solo","",None,[]):
            f = job(CLICK,mode=other).failure()
            self.assertFalse(matches(f,0,1,other))
            doc = dict(mode="joint",modeId=other)
            observe(doc,dict(decision="ready unverified",round=1,readyFailure=f))
            self.assertNotIn("readyInterruption",doc)

    def test_report_on_disk_retains_input_but_no_success(self):
        from desktop_worker import Report
        import json
        with tempfile.TemporaryDirectory() as d:
            r = Report(Path(d),dict(mode="joint",session="offline",device="adb"))
            f = job(CLICK).failure()
            r.observe(dict(decision="ready unverified",round=1,readyFailure=f))
            r.observe(dict(decision="deployment unverified",round=1,readyRequested=True,readyInput="sent"))
            r.observe(dict(decision="stop",round=1))
            doc = json.loads((Path(d)/"status.json").read_bytes())
            self.assertEqual(doc["readyInterruption"],f)
            self.assertEqual(doc["unverifiedReady"],1)
            self.assertEqual(doc["unverifiedDeployments"],1)
            self.assertFalse(doc.get("readyRounds"))
            self.assertFalse(doc.get("keptRosterReady"))


if __name__ == "__main__":
    unittest.main()
