"""Confirm only the current nested Ready offer. All inputs are in memory."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP/"tools"))
import desktop_recovery as recovery


class NestedReadyTests(unittest.TestCase):
    def setUp(self):
        self.flow = NS(recognition_data=lambda r:r.rows, Frame=lambda *_: NS(hit=lambda n:n=="Battle.ReadyPrompt"))
        names = recovery._READY_STEPS
        self.once, self.click = names
        self.hits = dict.fromkeys(names, 1)
        self.nodes = {name:NS(name=name, node_id=10+i, completed=True,
                        action=NS(action_id=30+i, name=name, success=True, action="Click" if i else "DoNothing"),
                        recognition=NS(reco_id=20+i, rows=[dict(readyRound=3,desktopReadyOrigin=f"token/{i}")]))
                      for i,name in enumerate(names)}
        resource = lambda _:dict(repeat=1,pre_delay=0,action=dict(type="Click",
                               param=dict(target="Battle.ReadyOnce",target_offset=[0]*4)))
        self.context = NS(tasker=NS(get_latest_node=self.nodes.get),get_node_data=resource,
                          get_hit_count=lambda k:self.hits.get(k,0))
        self.session = NS(resource=NS(get_node_data=resource))
        self.argv = NS(task_detail=NS(task_id=9,nodes=[]),image=None)

    def check(self, marker="token", pc=False, times=(10.2,10.4)):
        with patch.object(recovery,"perf_counter",side_effect=times):
            return recovery._own_ready_prompt(self.flow,self.context,self.argv,(9,10),3,self.session,pc,
                                              nested_marker=marker)

    def test_previous_or_mixed_tasks_and_reversed_marks_fail(self):
        self.assertTrue(self.check())
        self.assertFalse(self.check("earlier"))
        self.assertFalse(self.check(None))
        self.assertFalse(self.check(pc=True))
        self.assertFalse(self.check(times=(10.1,12.01)))
        self.assertFalse(self.check(times=(13,)))
        self.argv.task_detail.task_id = 10
        self.assertFalse(self.check())
        self.argv.task_detail.task_id = 9
        self.argv.task_detail.nodes = list(self.nodes.values())
        self.assertFalse(self.check())
        self.argv.task_detail.nodes = []
        for key in (self.once,self.click):
            for bad in ("duplicate","missing",dict(readyRound=4),dict(readyRound=3.0),
                        dict(desktopReadyOrigin="token/2"),dict(desktopReadyOrigin="older/1")):
                with self.subTest(change=bad,node=key):
                    node = self.nodes[key]
                    rows = node.recognition.rows
                    old = deepcopy(rows)
                    if bad == "duplicate":
                        rows.append(old[0])
                    elif bad == "missing":
                        del rows[0]["desktopReadyOrigin"]
                    else:
                        rows[0].update(bad)
                    self.assertFalse(self.check())
                    node.recognition.rows = old

    def test_no_replay_or_prior_prompt(self):
        for key,count in ((self.once,0),(self.once,True),(self.click,2),("Battle.ResumeReady",1),
                          ("Battle.ConfirmReady",1),(self.click,0)):
            with self.subTest(key=key,count=count), patch.dict(self.hits,{key:count}):
                self.assertFalse(self.check())
        del self.nodes[self.once]
        self.assertFalse(self.check())

    def test_action_identity_and_order(self):
        a,b = self.nodes.values()
        for target,attr,value in ((a,"completed",False),(b,"node_id",10),(b.recognition,"reco_id",19),
                                   (a.action,"action","Click"),(b.action,"action_id",33),(a.action,"success",False),
                                   (b.action,"name","Other"),(b.action,"success",False),(b.action,"action","Swipe")):
            with self.subTest(attr=attr,value=value), patch.object(target,attr,value):
                self.assertFalse(self.check())


def replay(*, late=False):
    """Run with --frames and bundled Python. Only the modal is synthetic.

    The modal uses the confirmation rectangle extracted from the original R3
    log. Before and after are archived R3 frames, not a real action receipt.
    """
    sys.path.insert(0,str(KIT))
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    os.chdir(KIT)
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import flow
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers, run_sequence
    from desktop_worker import DesktopLive
    import desktop_ready_dispatch as dispatch

    def read(p):
        with Image.open(p) as im:
            return np.asarray(im.convert("RGB").resize((1280,720),Image.Resampling.BILINEAR))[:,:,::-1].copy()

    class Memory(OfflineController):
        def click(self,x,y,*args):
            self.taps.append([x,y])
            if len(self.taps)==2:
                self.image = after
            return True

        def touch_down(self,contact,x,y,pressure):
            return self.click(x,y)

        def touch_up(self,*ignored):
            return True

    class Native:
        def flow(self,action,*,screen_tasks=None,**kw):
            return flow.execute(screen_tasks or self.tasker,{"buttons":{}},action,None,None,3000,**kw)

    class Worker(DesktopLive,Native):
        pass

    before = read(ROOT/".runtime/trial10/joint034-mid3.png")
    folder = ROOT/"runs/desktop/joint034-live-01-b/live/alpha-ark/maa/on_error"
    after = read(folder/"2026.12.23-00.00.31.982897_DeviceCache.png")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctrl = Memory(before)
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource,ctrl)
    tasker.screen_recognizers = SessionRecognizers(resource)
    tasker.screen_recognizers.desktop_dispatch_required = True
    analyze,run,latest = flow.NavigationRecognition.analyze,flow.run_task,Tasker.get_latest_node
    previous = {}

    def scripted(nav,context,argv):
        kind = json.loads(argv.custom_recognition_param)
        if kind == "r3TestPrompt":
            return (937,464,66,38) if len(ctrl.taps)==1 else None
        if kind == "rememberRound" and len(ctrl.taps)==1:
            if scenario == "otherRound":
                return nav.AnalyzeResult((0,0,1,1),dict(readyRound=4))
            return None
        return analyze(nav,context,argv)

    def modal(port,entry,override=None):
        settings = dict(override or {})
        if entry == "Battle.ReadyBattle":
            settings["Battle.ReadyPrompt"] = dict(recognition="Custom", custom_recognition="ArkNavigation",
                                                   custom_recognition_param="r3TestPrompt")
        return run(port,entry,settings)

    def stale(current,name):
        if name in previous and scenario == "priorClick" and name=="Battle.ClickReady":
            return previous[name]
        node = latest(current,name)
        if scenario == "nested" and name in recovery._READY_STEPS:
            previous[name] = node
        return node

    flow.NavigationRecognition.analyze = scripted
    flow.run_task = modal
    Tasker.get_latest_node = stale
    veto = False
    def guard():
        if veto:
            raise RuntimeError("late veto")

    guard_event = dispatch.Dispatch.on_event
    def inject(self, context, phase, details):
        nonlocal veto
        if late and phase == stage and details.get("name") == target:
            veto = True
        return guard_event(self, context, phase, details)

    if late:
        dispatch.Dispatch.on_event = inject
    recovery._install_ready(flow, guard)
    cases = ("direct","nested","priorClick","otherRound")
    if late:
        cases = ("clickMatch", "confirmMatch", "clickStart", "confirmStart")
    for scenario in cases:
        veto = False
        stage = "Node.Recognition.Succeeded" if scenario.endswith("Match") else "Node.Action.Starting"
        target = dispatch.CLICK if scenario.startswith("click") else dispatch.CONFIRM
        ctrl.taps, ctrl.image = [], before
        worker = Worker()
        worker.a,worker.guard,worker.tasker = NS(multi=True),Mock(),tasker
        worker.state = NS(game=0,round=3,mode_id="mode_multi_funny")
        def task(port):
            proofs.append(worker.flow("ready-battle",screen_tasks=port,expected_round=3)["readyProof"])
        proofs = []
        valid = scenario in ("direct","nested")
        try:
            if scenario=="direct":
                task(None)
            else:
                run_sequence(tasker,[task],name="Check.R3")
        except RuntimeError as exc:
            if late:
                assert "late veto" in str(exc), (scenario, str(exc))
                assert bool(getattr(tasker.screen_recognizers, "desktop_pending_stop", None)) == scenario.endswith("Start")
                dispatch.drain(tasker.screen_recognizers)
                assert not tasker.running and not tasker.stopping
            else:
                assert not valid and "Ready round changed or unreadable" in str(exc), (scenario,str(exc))
        else:
            assert valid and len(proofs)==1 and proofs[0]["confirmedPrompt"] is True
            assert proofs[0]["round"]==3 and proofs[0]["signal"]=="Battle.InProgress"
            assert proofs[0]["hudSeconds"]==[18,18] and proofs[0]["clicks"]==1
            assert len(proofs[0]["inputChecks"]) == 2
        if scenario=="nested":
            assert set(previous)==set(recovery._READY_STEPS)
        try:
            task(None)
        except RuntimeError as exc:
            assert "不重复" in str(exc)
        else:
            raise AssertionError("repeated input")
        if late:
            assert veto and not proofs and len(ctrl.taps)==int(target==dispatch.CONFIRM)
            print(json.dumps(dict(case=scenario, stage=stage, target=target, taps=ctrl.taps,
                                  deviceInputs=0, retryBlocked=True, exited=True)),flush=True)
            continue
        assert len(ctrl.taps)==1+int(valid) and bool(proofs)==valid
        # OCR on mid3 and on the original click capture may differ by a few
        # pixels. Check the Ready button, not a different image's text bounds.
        assert 1100<ctrl.taps[0][0]<1270 and 80<=ctrl.taps[0][1]<=145, ctrl.taps
        if valid:
            assert 937<=ctrl.taps[1][0]<=1003 and 464<=ctrl.taps[1][1]<=502
        print(json.dumps(dict(offline=True,deviceInputs=0,scriptedPrompt=True,case=scenario,
                              taps=ctrl.taps,proofs=proofs,retryBlocked=True)))


if __name__=="__main__":
    if "--dispatch" in sys.argv:
        replay(late=True)
    else:
        replay() if "--frames" in sys.argv else unittest.main()
