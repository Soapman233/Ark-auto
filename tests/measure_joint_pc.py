"""Alternate clean processes on the six surviving PC failure frames."""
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
OUT=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment055")).resolve()


def measure(label):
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
        click=touch_down=touch_move=touch_up=swipe=press_key=refuse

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
    assert resources.use_cpu()
    for bundle in ("resource","resource_pc"):
        assert resources.post_bundle(KIT/bundle).wait().succeeded
    ctrl=Passive(frames[0])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port=Tasker()
    assert port.bind(resources,ctrl)
    port.screen_recognizers=SessionRecognizers(resources)
    start=perf_counter()
    if label=="warm":
        from desktop_worker import DesktopLive
        class Offline:
            def _connect(self):
                self.tasker=port
        class Benchmark(DesktopLive,Offline):
            pass
        live=Benchmark()
        live.guard=NS(check=lambda: None,pc=True)
        live.a=NS(multi=True)
        live.req=dict(device="pc",mode="joint")
        live.report=NS(doc={},write=lambda *a,**kw: None)
        live._connect()
        assert live.report.doc["shopWarm"] and live.report.doc["nativeTextWarm"]
    warm=round(1000*(perf_counter()-start),2)
    proc=psutil.Process()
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
                                 round=view["match"]["round"],slotCount=len(view["self"]["shop"].get("slots") or []),
                                 wall=round(1000*(end-start),3),cpu=round(1000*(total-cpu),3)))
    hook.uninstall()
    print(json.dumps(dict(label=label,threads=proc.num_threads(),warmMs=warm,
                 privateMiB=round(proc.memory_info().private/1048576,1),inputs=ctrl.inputs,rows=data)))


def compare():
    sample=[]
    for label in ("cold","warm","warm","cold"):
        p=subprocess.check_output([str(KIT/"runtime/python.exe"),"-B","-X","utf8",__file__,label],timeout=180)
        data=json.loads(p)
        assert data["label"]==label and data["inputs"]==0
        sample.append(data)
        for j,r in enumerate(data["rows"]):
            assert (r["file"],r["state"])==tuple(sample[0]["rows"][j%6][k] for k in ("file","state"))
        print(label,data["threads"],data["warmMs"],round(sum(r["cpu"] for r in data["rows"])),flush=True)
    summary={}
    for label in ("cold","warm"):
        trials=[s for s in sample if s["label"]==label]
        rows=[r for s in trials for r in s["rows"] if r["rep"]>0]
        wall=[r["wall"] for r in rows]
        summary[label]=dict(reads=len(rows),medianMs=round(median(wall),2),p95Ms=sorted(wall)[ceil(.95*len(rows))-1],
                    cpuSec=round(sum(r["cpu"] for r in rows)/1000,3),wallSec=round(sum(wall)/1000,3),
                    threads=[s["threads"] for s in trials],privateMiB=[s["privateMiB"] for s in trials],
                    warmMs=[s["warmMs"] for s in trials])
    OUT.mkdir(exist_ok=True,parents=True)
    report=dict(offline=True,deviceInputs=0,live=False,summary=summary,results=sample,
                scope="PC failure PNGs; native PC resources, no game/capture. Warm-up and first pass excluded.")
    (OUT/"pc-cpu.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print(json.dumps(summary))


if __name__=="__main__":
    if len(sys.argv)==2:
        measure(sys.argv[1])
    else:
        compare()
