"""Compare PC builds on the same six archived images with --baseline DIR.

The no-argument run preserves the earlier CPU-only cold/warm comparison.
Both modes require local replay data and refuse controller input.
"""
from hashlib import sha256
from pathlib import Path
from statistics import median
from math import ceil
from time import perf_counter,process_time
from types import SimpleNamespace as NS
import sys
import os
import json
import subprocess

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
CAP=ROOT/".runtime/ark-full/ArkHarness/logs/live/alpha-ark/maa/on_error"
COMPARE="--baseline" in sys.argv
OUT=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/("runs/desktop/assessment094/perf" if COMPARE
                                                  else "runs/desktop/assessment055"))).resolve()


def measure(label):
    configured=label in ("baseline","candidate")
    sys.argv=sys.argv[:1]
    sys.path[:0]=[str(APP/"tools"),str(KIT)]
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    import psutil
    from maa.tasker import Tasker
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from harness.screen.native import OfflineController
    from harness.screen.device.hud import merge,read_json
    from harness.screen.read import Reader,CATALOG,read_screen
    from harness.screen.session import SessionRecognizers
    from desktop_probe import decode_frame
    import desktop_text,ladder_vision
    from ladder_performance import install_field_budget

    class Passive(OfflineController):
        inputs=captures=0
        def screencap(self):
            self.captures+=1
            return self.image
        def refuse(self,*a):
            self.inputs+=1
            return False
        click=touch_down=touch_move=touch_up=swipe=press_key=key_down=key_up=refuse
        start_app=stop_app=input_text=click_key=scroll=refuse

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    hook=ladder_vision.install()
    files=sorted(f for f in CAP.glob("2026.12.21-22.*.png") if f.stat().st_size>100000)
    assert len(files)==6
    frames=[decode_frame(f,True) for f in files]
    slots=merge(read_json(KIT/"calib/slots.json"),read_json(KIT/"calib/pc/slots.json"))
    reader=Reader(CATALOG,slots)
    resources=Resource()
    bundles=["resource","resource_pc"]
    normalize=None
    if configured:
        from harness.screen.device.win32 import normalize_frame
        normalize=normalize_frame
        bundles.append("resource_pc_keys")
    else:
        assert resources.use_cpu()
    for bundle in bundles:
        assert resources.post_bundle(KIT/bundle).wait().succeeded
    if configured:
        assert resources.get_node_data("Battle.ClickReady")["action"]["type"]=="LongPressKey"
    ctrl=Passive(frames[0])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port=Tasker()
    assert port.bind(resources,ctrl)
    port.screen_recognizers=SessionRecognizers(resources,normalize)
    proc=psutil.Process()
    start,cpu=perf_counter(),process_time()
    if label!="cold":
        from desktop_worker import DesktopLive
        class Offline:
            def _connect(self):
                self.tasker=port
                self.controller=ctrl
        class Benchmark(DesktopLive,Offline):
            pass
        live=Benchmark()
        live.guard=NS(check=lambda: None,pc=True)
        live.a=NS(multi=True)
        live.req=dict(device="pc",mode="joint")
        live.report=NS(doc={},write=lambda *a,**kw: None)
        live._connect()
        assert live.report.doc["shopWarm"] and live.report.doc["nativeTextWarm"]
        if label=="candidate":
            assert live.report.doc["nativeDigitsWarm"] is True
    warm=round(1000*(perf_counter()-start),2)
    warm_cpu=round(1000*(process_time()-cpu),2)
    started=proc.num_threads()
    assert ctrl.captures==0 and ctrl.inputs==0
    data=[]
    with desktop_text.joint_observations():
        for rep in range(4):
            for f,frame in zip(files,frames):
                ctrl.image=frame
                before=ctrl.captures
                start,cpu=perf_counter(),process_time()
                view=read_screen(port,reader)
                end,total=perf_counter(),process_time()
                assert ctrl.captures==before+1 and not ctrl.inputs
                data.append(dict(rep=rep,file=f.name,state=sha256(json.dumps(view,sort_keys=True).encode()).hexdigest(),
                                 threads=proc.num_threads(),privateMiB=round(proc.memory_info().private/1048576,1),
                                 round=view["match"]["round"],slotCount=len(view["self"]["shop"].get("slots") or []),
                                 wall=round(1000*(end-start),3),cpu=round(1000*(total-cpu),3)))
    hook.uninstall()
    print(json.dumps(dict(label=label,threads=proc.num_threads(),warmMs=warm,warmCpuMs=warm_cpu,
                 initialThreads=started,frames=[sha256(f.read_bytes()).hexdigest() for f in files],
                 modules={n:sha256((APP/"tools"/n).read_bytes()).hexdigest()
                          for n in ("desktop_worker.py","desktop_text.py","ladder_vision.py")},
                 privateMiB=round(proc.memory_info().private/1048576,1),inputs=ctrl.inputs,rows=data)))


def compare(baseline=None):
    first,second=("baseline","candidate") if baseline else ("cold","warm")
    sample=[]
    for label in (first,second,second,first):
        app=baseline if label=="baseline" else APP
        runtime=app/".runtime/ark-full/ArkHarness/runtime/python.exe"
        p=subprocess.check_output([str(runtime),"-I","-B","-X","utf8",__file__,label],timeout=180,
                                  env=dict(os.environ,ARK_DESKTOP_REPLAY_ROOT=str(app)))
        data=json.loads(p)
        assert data["label"]==label and data["inputs"]==0 and len(data["rows"])==24
        sample.append(data)
        assert data["frames"]==sample[0]["frames"]
        for j,r in enumerate(data["rows"]):
            assert (r["file"],r["state"])==tuple(sample[0]["rows"][j%6][k] for k in ("file","state"))
        print(label,data["threads"],data["warmMs"],round(sum(r["cpu"] for r in data["rows"])),flush=True)
    summary={}
    for label in (first,second):
        trials=[s for s in sample if s["label"]==label]
        assert trials[0]["modules"]==trials[1]["modules"]
        rows=[r for s in trials for r in s["rows"] if r["rep"]>0]
        wall=[r["wall"] for r in rows]
        summary[label]=dict(reads=len(rows),medianMs=round(median(wall),2),p95Ms=sorted(wall)[ceil(.95*len(rows))-1],
                    cpuSec=round(sum(r["cpu"] for r in rows)/1000,3),wallSec=round(sum(wall)/1000,3),
                    threads=[s["threads"] for s in trials],privateMiB=[s["privateMiB"] for s in trials],
                    warmMs=[s["warmMs"] for s in trials],
                    warmAndFirstMs=[round(s["warmMs"]+s["rows"][0]["wall"],2) for s in trials],
                    warmAndFirstCpuMs=[round(s["warmCpuMs"]+s["rows"][0]["cpu"],2) for s in trials],
                    initialThreads=[s["initialThreads"] for s in trials],
                    firstThreads=[s["rows"][0]["threads"] for s in trials])
    OUT.mkdir(exist_ok=True,parents=True)
    report=dict(offline=True,deviceInputs=0,live=False,summary=summary,results=sample,
                provider="default" if baseline else "cpu",keys=bool(baseline),
                scope="Saved PC images only. Steady-state times exclude warm-up and first pass.")
    (OUT/("pc-builds.json" if baseline else "pc-cpu.json")).write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print(json.dumps(summary))


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Requires assertions")
    if len(sys.argv)==3 and COMPARE:
        compare(Path(sys.argv[2]).resolve())
    elif len(sys.argv)==2 and sys.argv[1] in ("baseline","candidate","cold","warm"):
        measure(sys.argv[1])
    elif len(sys.argv)==1:
        compare()
    else:
        raise SystemExit("Expected --baseline DIR or no arguments")
