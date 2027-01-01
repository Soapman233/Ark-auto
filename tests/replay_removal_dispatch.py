"""Exercise joint board removal with the native task runner, synthetic OCR and an in-memory controller."""
from pathlib import Path
import json
import os
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"


def replay(folder, *, baseline=False):
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="2")
    os.chdir(KIT)
    sys.path[:0] = [str(APP/"tools"), str(KIT)]
    import numpy as np
    from maa.custom_recognition import CustomRecognition
    from maa.define import MaaControllerFeatureEnum, LoggingLevelEnum
    from maa.tasker import Tasker
    from harness.screen import native, capture, read, sell, withdraw
    from harness.screen.session import task_recognition
    import desktop_sale_guard as guard

    class Recorder(native.OfflineController):
        def get_features(self):
            return MaaControllerFeatureEnum.UseMouseDownAndUpInsteadOfClick

        def touch_down(self, contact, x, y, pressure):
            self.events.append(["down", contact, x, y])
            self.held.add(contact)
            return True

        def touch_up(self, contact):
            self.events.append(["up", contact])
            self.held.discard(contact)
            return True

    ctrl = Recorder(np.zeros((720,1280,3), np.uint8))
    ctrl.held, ctrl.events = set(), []
    assert ctrl.set_screenshot_use_raw_size(True)
    assert ctrl.post_connection().wait().succeeded
    tasker = capture.session(controller=ctrl, log_dir=folder/"native",
                             catalog=KIT/"engines/newsim-lifted/data/versions/act3autochess-v3_1_1").tasker
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    guard.install()
    s = tasker.screen_recognizers
    s.desktop_dispatch_required = True
    original = guard._Removal.starting
    matched = getattr(guard._Removal, "matched", None)
    rows = []

    for moving in (False, True):
        name, entry, node, mod, key = (
            ("move","Withdraw.Board","Withdraw.Click",withdraw,"ArkWithdraw") if moving else
            ("sell","Board.Sell","Board.ClickSell",sell,"ArkSell"))
        tests = ("normal","stall","focus","reassigned","reconnect","roster","guard_time")
        for trial in tests if baseline else (*tests,"adb_normal","adb_expired","adb_target"):
            pc = not trial.startswith("adb_")
            s.desktop_pc_controller = ctrl if pc else None
            state = NS(game=0, round=6, reconnecting=False)
            piece = NS(uid=5,kind="chess",id="ordinary")
            loc = dict(area="board", key="9,8", piece=piece)
            now = [101.]
            okay = [True]
            error = None
            ctrl.events.clear()
            box = (505,307,43,56) if moving else (726,333,48,25)
            def analyze(ctx,args):
                return box if moving else CustomRecognition.AnalyzeResult(box, dict(before=dict(round=6)))
            def check():
                if not okay[0]:
                    raise RuntimeError("simulated loss")
                if trial=="guard_time" and now[0]>105:
                    now[0]+=1.
            def starting(gate, ctx, details):
                original(gate,ctx,details)
                if details["name"]!=node:return
                if trial=="stall":now[0]=120.
                if trial=="guard_time":now[0]=111.
                if trial=="focus":okay[0]=False
                if trial=="reassigned":live.row["commandId"]="next"
                if trial=="reconnect":state.reconnecting=True
                if trial=="roster":loc["key"]="9,7"
            def recognition(gate, ctx, details):
                if details.get("name")==node:
                    if trial=="adb_expired":now[0]=120.
                    if trial=="adb_target":
                        details=dict(details,reco_details=dict(details["reco_details"],box=[0,0,1,1]))
                matched(gate,ctx,details)
            live = s.desktop_wait_owner = NS(
                state=state, gd=NS(boss_round=14, hidden_round=15),
                guard=NS(check=check, pc=pc), tasker=tasker, controller=ctrl,
                track=NS(_loc_by_uid=lambda uid:loc),
                clock=NS(_pending_at=100.,layout_reserve=lambda *a,**kw:12),
                command=dict(name=name,uid=5), row=dict(commandId="selected",reserveSec=23.7),
                prep_deadline=lambda:124., _joint_ready_bounds=lambda:(124.,120),
                _removal=NS(rnd=6,piece=piece))
            if moving:live.command.update(to=dict(area="hand",idx=3))
            s.live.active = NS(live=NS(track=live.track,uid=5,options=dict(expected_round=6)) if moving else live)
            with (patch.object(guard, "perf_counter", lambda:now[0]),
                  patch.object(guard._Removal,"starting",starting),
                  patch.object(guard._Removal,"matched",recognition,create=True),
                  patch.object(read, "screen_integer", lambda *a:6),
                  patch.object(native.Frame,"text", lambda *a,**k:"52"),
                  task_recognition(tasker, key, NS(analyze=analyze))):
                try:
                    # Skip navigation. The native final action, callback ordering,
                    # generated target and controller forwarding stay intact.
                    mod.run_task(tasker,entry,{entry:dict(next=[node])})
                except RuntimeError as exc:
                    error=str(exc)
            assert not ctrl.held
            assert not set(vars(ctrl)) & {"key_down","key_up","touch_down","touch_up"}
            rows.append(dict(name=name,trial=trial,events=ctrl.events.copy(),error=error,
                             receipt=live.row.get("removalClock")))
            print(name,trial,ctrl.events,error,flush=True)
            s.live.active = s.desktop_wait_owner = None
    (folder/"cases.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
    if not baseline:
        assert len(rows)==20
        for row in rows:
            if row["trial"] in ("normal","adb_normal"):
                assert not row["error"] and [e[0] for e in row["events"]]==["down","up"],row
                assert row["receipt"]["recognitionId"]>0 and row["receipt"]["taskId"]>0
                assert bool(row["receipt"].get("pcPressChecked"))==(row["trial"]=="normal")
            else:
                assert not row["events"] and row["error"] and row["receipt"] is None,row
    return rows


if __name__=="__main__":
    replay(Path(sys.argv[1]), baseline=sys.argv[2:]==["--baseline"])
