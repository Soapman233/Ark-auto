"""One isolated Python worker lifecycle with Maa's in-memory controller.

No device is initialized. The replay refuses socket connections and child
processes. A fresh private test root keeps both real stop files untouched.
--deployment includes the first drag and a real held frame from a different
mode. The worker must release it without moving to a target or claiming success.
--native-deployment lets Maa normalize the archived 1920x1080 tutorial frames.
The archived foreign frame is already 1280x720 and stays at that size.
"""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
BUNDLE=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=BUNDLE/".runtime/ark-full/ArkHarness"


def run(*,deployment=False,native=False):
    deployment=deployment or native
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1")
    sys.path[:0]=[str(BUNDLE/"tools"),str(KIT),str(ROOT/"tests")]
    import desktop_worker as worker
    import desktop_course as course
    import numpy as np
    from PIL import Image
    from test_desktop_course import request

    files={n:f"trial10/training034-f{n}.png" for n in range(34,43 if deployment else 41)}
    if deployment:
        files["foreignHeld"]="live-steps/1797743660051.png"
    dataset={}
    for key,name in files.items():
        with Image.open(ROOT/".runtime"/name) as im:
            rgb=im.convert("RGB")
            if native:
                assert im.size==((1280,720) if key=="foreignHeld" else (1920,1080))
            else:
                rgb=rgb.resize((1280,720),Image.Resampling.BILINEAR)
            dataset[key]=np.asarray(rgb)[:,:,::-1].copy()
    sequence=list(dataset)

    original=Path.cwd()
    with TemporaryDirectory() as tmp, ExitStack() as owner:
        root=Path(tmp).resolve()
        folder=root/"runs/desktop"
        folder.mkdir(parents=True)
        (root/".runtime").mkdir()
        req=request("preview_bison")
        import _winapi
        import desktop_control
        pid = os.getppid()
        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | 0x1000, False, pid)
        try:
            req.update(ownerPid=pid,ownerCreatedUtcFileTime=desktop_control.created_at(handle),session="fixture-043")
        finally:
            _winapi.CloseHandle(handle)
        if deployment:
            req.update(firstDeployment=True,session="fixture-047")
        # Supply the same live, per-session owner handle as the Windows UI.
        import ctypes
        from ctypes import wintypes
        import uuid
        from desktop_stop_channel import event_name
        req["stopChannel"] = uuid.uuid4().hex
        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateEventW
        create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        create.restype = wintypes.HANDLE
        event = create(None, True, False, event_name(req))
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())
        owner.callback(_winapi.CloseHandle, event)
        session=folder/req["session"]
        session.mkdir()
        path=session/"request.json"
        path.write_text(json.dumps(req),encoding="utf8")
        args=[str(BUNDLE/"tools/desktop_worker.py"),"--request",str(path)]
        # Reject the request once with the per-session STOP flag present.
        rejected=root/"safety"
        rejected.mkdir()
        (rejected/"STOP").touch()
        with patch.object(worker,"RUNS",folder),patch.object(worker,"ROOT",root):
            with patch.object(worker,"launch",side_effect=AssertionError("unexpected launch")) as launch:
                assert worker.run(req,rejected)==0
                assert json.loads((rejected/"status.json").read_text(encoding="utf8"))["state"]=="stopped"
                launch.assert_not_called()
        samples,clicks,drag=[],[],[]
        observed={}
        def fake_connect(adb,address,**kw):
            from harness.screen.native import OfflineController
            from harness.config import CONFIG
            assert CONFIG.resolve()==session/"config.yaml",CONFIG
            assert address==course.TOKEN and adb==Path(sys.executable) and not kw.get("mumu")
            class TestController(OfflineController):
                @property
                def cached_image(self):
                    image=super().cached_image
                    if native:
                        assert image.shape==(720,1280,3),image.shape
                        observed[samples[-1]]=sha256(image.tobytes()).hexdigest()
                    return image

                def screencap(self):
                    n=sequence[len(samples)] if len(samples)<len(sequence) else "exhausted"
                    samples.append(n)
                    if n not in dataset:
                        return np.zeros((720,1280,3),dtype=np.uint8)
                    return dataset[n]
                def click(self,x,y,*_):
                    clicks.append([samples[-1],x,y])
                    return True
                def touch_down(self,contact,x,y,*args):
                    if samples[-1] in (35,38):
                        return self.click(x,y)
                    drag.append(["down",samples[-1],x,y])
                    return True
                def touch_move(self,contact,x,y,*args):
                    drag.append(["move",samples[-1],x,y])
                    return True
                def touch_up(self,*args):
                    if samples[-1] not in (35,38):
                        drag.append(["up",samples[-1]])
                    return True
            controller=TestController(dataset[34])
            if native:
                assert controller.set_screenshot_target_long_side(1280)
            else:
                assert controller.set_screenshot_use_raw_size(True)
            assert controller.post_connection().wait().succeeded
            return controller

        start=course.start
        def isolated_start(*a,**kw):
            from harness.screen import capture
            with patch.object(capture,"connect",fake_connect):
                return start(*a,**kw)

        def deny(*args,**kw):
            raise AssertionError("No device or process access in this fixture")

        try:
            with patch.object(worker,"RUNS",folder),patch.object(worker,"ROOT",root),patch.object(sys,"argv",args), \
                 patch.dict(os.environ,LOCALAPPDATA=tmp), \
                 patch.object(worker,"find_adb",return_value=Path(sys.executable)), \
                 patch("desktop_capture.renderer",return_value=None),patch("ladder_adb.local_server",return_value=True), \
                 patch("ladder_adb.foreground",return_value=b"topResumedActivity= com.hypergryph.arknights/test"), \
                 patch.object(course,"start",isolated_start),patch("socket.create_connection",deny),patch("subprocess.Popen",deny):
                rc=worker.main()
                sys.argv=args
                try:
                    worker.main()
                except FileExistsError:
                    duplicate=True
                else:
                    raise AssertionError("Replayable request")
        finally:
            os.chdir(original)
        status=json.loads((session/"status.json").read_text(encoding="utf8"))
        handoff="inspectDeployment" if deployment else "deployment"
        assert rc==0 and status.get("handoff")==handoff,(status,(session/"worker.log").read_text(encoding="utf8")[-1200:])
        assert status["state"]=="stopped" and status["controls"]==2 and status["actions"]==2
        assert status.get("pendingLesson")==("deploy" if deployment else None) and status["model"]=="入门引导"
        assert clicks==([[35,1521,906],[38,1521,1023]] if native else [[35,1014,604],[38,1014,682]]),clicks
        steps=status["lessonSteps"]
        assert [r["page"] for r in steps]==["preview_bison","purchase_bison"]+(["deploy"] if deployment else [])
        assert all(e["state"]=="confirmed" for e in steps[:2])
        result=dict(offline=True,deviceInputs=0,frames=samples,transport="OfflineController",clicks=clicks,
                    source="archived frames with simulated foreground and input",stoppedBeforeLaunch=True,
                    duplicateRejected=duplicate,controls=status["controls"],handoff=status["handoff"],
                    readings=steps)
        if deployment:
            attempt=steps[-1]
            if (BUNDLE/"tools/desktop_text.py").is_file():
                assert status["tutorialText"]["fast"]>0 and not status["tutorialText"]["disabled"]
                result["tutorialText"]=status["tutorialText"]
            assert samples==sequence,(samples,status["message"])
            x,y,lift=(1385,723,603) if native else (923,482,402)
            assert drag==[["down",42,x,y],["move",42,x,lift],["up","foreignHeld"]],drag
            if native:
                assert list(observed)==sequence
                assert steps[1].get("coveredBench") is True and steps[1]["next"]=="deploy",steps[1]
                assert steps[1]["after"]==[observed[k] for k in (39,40)]
                assert attempt["before"]==[observed[k] for k in (40,42)]
                result.update(scaling="Maa",tutorialSize=[1920,1080],heldSize=[1280,720],
                              recognitionSize=[1280,720],frameDigests=observed)
            else:
                assert attempt["before"]==[sha256(dataset[k].tobytes()).hexdigest() for k in (40,42)]
            assert attempt["inputs"]==["down","lift","up"] and attempt["state"]=="pending"
            assert not attempt["after"] and not attempt["observations"]
            result.update(firstDeployment=True,actions=status["actions"],pendingLesson=status["pendingLesson"],
                          drag=drag,heldFrame=files["foreignHeld"],simulatedHeld=False,
                          reason=status["message"],verifiedDeployment=False)
        else:
            assert not drag
        return result


if __name__=="__main__":
    native=sys.argv[1:]==["--native-deployment"]
    deployment=native or sys.argv[1:]==["--deployment"]
    if sys.argv[1:] not in ([],["--frames"]) and not deployment:
        raise SystemExit("Usage: test_desktop_course_worker.py [--frames | --deployment | --native-deployment]")
    sys.argv=sys.argv[:1]
    result=run(deployment=deployment,native=native)
    if deployment:
        dest=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment047"))/"course-worker"
        dest.mkdir(exist_ok=True,parents=True)
        name="source.json" if BUNDLE==ROOT else "bundle.json"
        target=dest/("native-"+name if native else name)
        target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(result,ensure_ascii=False))
