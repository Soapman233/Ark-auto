"""Offline replay of a skipped R1 placement. No game, controller connection or ADB.

The static archive has ONE valid HUD. A matching second frame token and the
terminal mode label are scripted only in the positive integration test. Use
the actual Maa job, router, active recognizers, ledger, deadline, Ready and
native trace audit in both the positive and negative cases.
"""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter,sleep,time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from test_desktop_move_unsent import replay,APP,KIT,OUT,MODE,guard
import desktop_recovery as rec
import desktop_deployment_recovery as recovery
import desktop_hud as hud
from desktop_worker import Report

CASES=("frozen","changedCount","clockRollback","wrongRound","wrongMode","scriptedSuccess")


def replay_case(name,app,ctrl,resource,logs):
    from harness import live as harness
    from harness.screen import live_bridge,flow
    from harness.core.execution import SaleNotSent
    from harness.screen.board.layout import LayoutUnverified
    from desktop_probe import decode_frame
    from desktop_joint_audit import _deployment_fallback
    from desktop_move_audit import move_audit,_native
    # The archive starts immediately before the failed Prep.Move. Drive the
    # exact inner entry without replaying earlier purchases or the first swipe.
    inner=NS(dispatch=lambda owner,entry,facts:live_bridge.dispatch(owner,"Prep.Move",facts))
    rec._install(inner,app.guard.check,LayoutUnverified,SaleNotSent)
    app.catalog_dir=KIT/"data"
    app.slots=app.reader.slots
    app.report=Report(OUT,dict(app.req,session="offline-skip-"+name))
    app.report.write=Mock()
    del app.log
    rows=[dict(decision="prep start",round=1,t=time())]
    observed=[]
    read=hud.deployment_frame
    def inspect(*args,**kw):
        snap,view,band=read(*args,**kw)
        assert (snap["screen"],snap["prepSeconds"],snap["round"],band)==("preparation",20,1,"band_bonus")
        assert view["self"]["deployCount"]==1 and view["self"]["deployCap"]==8
        observed.append(deepcopy(snap))
        if len(observed)==2 and name!="frozen":
            # Only emulate a fresh capture ID. Never alter the original image.
            snap=dict(snap,frame="a"*64)
        return snap,view,band

    terminal=decode_frame(ROOT/".runtime/trial10"/("joint034-r3end.png" if name=="wrongRound" else "joint034-r1b.png"))
    class Monitor(flow.Frame):
        def rows(self,node,*args,**kw):
            if node=="Screen.Mode" and ctrl.events and name=="scriptedSuccess":
                # The archived R1 battle is standard, not ultimate. Only
                # the positive control overrides its recognized label.
                return [NS(text="终极模拟",score=.999)]
            return super().rows(node,*args,**kw)
        def text(self,node,*args,**kw):
            value=super().text(node,*args,**kw)
            if len(observed)==2 and not ctrl.events:
                if name=="changedCount" and node=="Screen.DeployCollapsed":
                    return "8"
                if name=="clockRollback" and node=="Screen.PrepSeconds":
                    return "21"
            return value
    def playback(kind,*args):
        if kind in ("Click","TouchDown"):
            ctrl.image=terminal
        return len(ctrl.events)<=2
    ctrl.playback=playback
    frozen=deepcopy(app.track.to_screen(include_overflow=True))
    steps=app.state.actions
    sleep(.03)
    started=perf_counter()
    reason=None
    with patch.object(hud,"deployment_frame",inspect),patch.object(flow,"Frame",Monitor), \
         patch.object(harness.Live,"log",lambda owner,row:rows.append(deepcopy(dict(row,t=time())))):
        try:
            assert inner.dispatch(app,"Live.Step",app.facts)=="Live.Yield"
        except RuntimeError as exc:
            if name=="scriptedSuccess":
                raise
            reason=str(exc)
        assert app.tasker.screen_recognizers.desktop_wait_owner is None
        assert getattr(app.tasker.screen_recognizers,"desktop_unsent_ready",None) is None
    elapsed=round((perf_counter()-started)*1000,1)
    assert len(observed)==2 and observed[0]["frame"]==observed[1]["frame"]
    assert app.state.actions==steps and frozen==app.track.to_screen(include_overflow=True)
    assert app.state.pending_action is None and set(app.state.dirty_areas)=={"board","hand"}
    assert app.report.doc["actions"]==0 and not app.report.doc.get("verifiedDeployments")
    assert not any(r.get("decision")=="prep" for r in rows)
    sends=[v[0] for v in ctrl.events]
    if name in ("frozen","changedCount","clockRollback"):
        assert not sends,ctrl.events
    else:
        assert sends==["TouchDown","TouchUp"],ctrl.events
    if name=="scriptedSuccess":
        assert not reason and [r["decision"] for r in rows[1:]]==["starting battle","prep recovery"],rows
        assert _deployment_fallback(rows[-1]) and rows[-1]["result"]["ready"]["readyProof"]["clicks"]==1
        assert app.report.doc["keptRosterReady"]==1 and app.report.doc["timedReady"]==1
        assert app.report.doc["readyRounds"]==[1] and app.report.doc["minReadyMarginSec"]>0
        assert app.facts["screen"]=="battle" and app.state.prep_round is None
        app.io_battle.assert_called_once()
        zone=datetime.now().astimezone().tzinfo
        flags,counts=move_audit(rows,logs,os.getpid(),zone,"adb",require_hud=True,require_source=True)
        if flags:
            print("trace",dict(flags),[(v["name"],v["success"]) for t,v in _native(logs,os.getpid(),zone,navigation=True)
                                        if t>=rows[0]["t"]-.003],flush=True)
        assert not flags and not sum(counts.values())
    else:
        assert reason and not any(r["decision"] in ("starting battle","prep recovery") for r in rows)
        assert rows[-1]["decision"]=="deployment unverified" and rows[-1]["moveProof"]["noInput"]
        assert not app.report.doc.get("keptRosterReady")
        app.io_battle.assert_not_called()
        if name!="frozen":
            assert [r["decision"] for r in rows[1:]]==["ready unverified","deployment unverified"],rows
            assert len(rows[-1]["recoveryChecks"])==2
            assert rows[-1]["readyRequested"] is True
        expected={"wrongRound":"回合不一致","wrongMode":"未核实本局多人模式",
                  "changedCount":"部署人数","clockRollback":"倒计时回退"}
        if name in expected:
            assert expected[name] in reason,reason
    if name!="frozen":
        # Re-entering the same round after either a rejected or a successful
        # Ready cannot click again. The first failure/receipt remains the last.
        before=list(ctrl.events)
        try:
            app.flow("ready-battle",expected_round=1)
        except RuntimeError as exc:
            assert "不重复" in str(exc)
        else:
            raise AssertionError("Repeated Ready")
        assert ctrl.events==before
    result=dict(case=name,elapsedMs=elapsed,rawHud=observed,offlineEvents=ctrl.events,
                outcome=reason or "synthetic continuation",rows=rows,deviceInputs=0,
                dragCount=0,ledgerUnchanged=True,simulatedRoundTransition=app.io_battle.called)
    (OUT/(name+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print(name,sends,reason or "synthetic continuation",flush=True)


class Rejection(unittest.TestCase):
    def test_ordinary_error_or_unbound_error_never_authorizes_ready(self):
        for e in (RuntimeError("未拖动"),guard.DeploymentNotSent("未拖动")):
            app=Mock()
            self.assertFalse(recovery.recover(app,e,Mock()))
            app.ready_battle.assert_not_called()

    def test_checks_require_same_count_time_and_two_distinct_frames(self):
        for case in ("ok","duplicate","reversed","jump","identity","cap","count","time","age","stopped"):
            with self.subTest(case=case):
                owner=NS(stop_event=None)
                action=NS(proof=dict(count=1,cap=8,noInput=dict(seconds=20)))
                reads=[]
                def take(live,guard,*,unsent):
                    self.assertTrue(unsent)
                    first=not reads
                    reads.append(True)
                    f="0" if first or case=="duplicate" else "1"
                    seconds=20 if first else {"reversed":21,"jump":12,"time":5}.get(case,19)
                    live._observation=dict(frame=f*64,prepSeconds=seconds)
                    return {"deployed":2 if case=="count" else 1,"cap":9 if case=="cap" else 8,
                            "stage":"other" if case=="identity" and not first else "expected"}
                with patch.object(recovery,"_same_round",return_value=case!="stopped"), \
                     patch.object(recovery,"_remaining",return_value=19),patch.object(recovery,"_frame",take), \
                     patch.object(recovery,"ready_context",lambda live,v:v), \
                     patch.object(recovery,"perf_counter",side_effect=[0,.001,.03,.24,4.5 if case=="age" else .25,.5]):
                    view=recovery._verify_pair(owner,action,(0,1),Mock(),[])
                self.assertEqual(bool(view),case=="ok")


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        target=Path(__file__).resolve()
        for name in CASES:
            subprocess.run([sys.executable,"-B","-X","utf8",str(target),"--case",name],check=True)
        result=dict(offline=True,deviceInputs=0,verifiedLive=False,
            setup="Actual R1 static HUD. First duplicate test has no substitutions. Other cases script a fresh second frame digest. The positive control also scripts the post-click mode on a different match's R1 battle. The wait loop is intercepted after dispatch.",
            cases=[json.loads((OUT/(n+".json")).read_bytes()) for n in CASES])
        (OUT/"recovery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    elif sys.argv[1:2]==["--case"] and sys.argv[2] in CASES:
        replay(lambda *args:replay_case(sys.argv[2],*args))
    else:
        unittest.main()
