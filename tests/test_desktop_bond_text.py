"""Read-only joint screen parity. No input, no emulator, no network."""
from copy import copy, deepcopy
import re
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter, process_time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path.insert(0,str(APP/"tools"))
import desktop_text as text

REGION=[380,64,16,45]
NAME="Screen.BondName"
SCENES={"r1":(1,0,4,0),"attach":(1,0,4,0),"err7":(8,7,11,8),
        "9mid":(9,7,11,8),"clear":(10,7,11,8),"r9late":(10,7,11,8)}


# Former v0.4.8 bond fast path, retained exclusively for offline cost/parity checks.
_NAME_PARAMS=dict(color_filter="",condition="",engine="Default",expected=[],index=0,
                  model="",only_rec=True,order_by="Horizontal",replace=[],
                  roi="Screen.BondRing",roi_offset=[-10,48,58,-26],threshold=.3)


def _anchor(frame,roi,names):
    if (not isinstance(roi,list) or len(roi)!=4 or any(type(n)is not int for n in roi)
            or roi[1:]!=[64,16,45] or not 210<=roi[0]<=1016):
        return None
    # Only the original native detector's boxes from this very frame qualify.
    row=frame.results.get("Screen.BondNameRow")
    if not row or not row.hit:
        return None
    mid=roi[0]+27
    hits=[r for r in row.filtered_results if abs(r.box[0]+r.box[2]/2-mid)<=22]
    if len(hits)!=1:
        return None
    r=hits[0]
    if not (.95<=r.score<=1 and r.text in names and len(names[r.text])==1
            and re.fullmatch(r"[\u3400-\u9fff]{2,6}",r.text)
            and 108<=r.box[1]<=126 and 8<=r.box[3]<=32):
        return None
    return r.text


def install_bonds(reader,engine):
    """Accelerate just the second name read. Discovery and layers stay native."""
    original=reader.read_bonds
    if not engine or getattr(original,"_desktop_text",False):
        return False
    def bonds(frame,scene,*,leader=False):
        if (scene!="preparation" or leader or engine.stats["disabled"]
                or frame.data("Screen.BondName").get("recognition")!={"type":"OCR","param":_NAME_PARAMS}):
            return original(frame,scene,leader=leader)
        view=copy(frame)
        native=view.text
        def text(node,**options):
            if (node=="Screen.BondName" and set(options)=={"min_score","roi"}
                    and options["min_score"]==.70):
                roi=options["roi"]
                name=_anchor(view,roi,reader.bonds)
                if name:
                    result=engine.line(view.image,(roi[0]-10,112,74,19),(name,))
                    if result:
                        return result[0]
            return native(node,**options)
        view.text=text
        try:
            return original(view,scene,leader=False)
        finally:
            del view.text
    bonds._desktop_text=True
    reader.read_bonds=bonds
    return True


class BondTextTests(unittest.TestCase):
    def fixture(self):
        import numpy as np
        engine=text.Text.__new__(text.Text)
        engine.stats=dict(checked=0,fast=0,disabled=False,paragraphHits=0)
        engine._infer=Mock(return_value=("灵巧",.999))
        detection=NS(box=[392,112,30,19],text="灵巧",score=.99)
        row=NS(hit=True,filtered_results=[detection])
        image=np.zeros((720,1280,3),np.uint8)
        frame=NS(image=image,results={"Screen.BondNameRow":row},text=Mock(return_value="原生"),
                 data=Mock(return_value={"recognition":{"type":"OCR","param":deepcopy(_NAME_PARAMS)}}))
        def read(f,scene,*,leader=False):
            return f.text(NAME,roi=REGION.copy(),min_score=.70), f.text("Screen.BondLayers")
        reader=NS(bonds={"灵巧":[("skillfulShip",{})]},read_bonds=read)
        self.assertTrue(install_bonds(reader,engine))
        return reader,engine,frame,row

    def test_same_frame_name_only_and_no_double_install(self):
        reader,engine,frame,row=self.fixture()
        self.assertFalse(install_bonds(reader,engine))
        original=frame.text
        self.assertEqual(reader.read_bonds(frame,"preparation"),("灵巧","原生"))
        original.assert_called_once_with("Screen.BondLayers")
        self.assertIs(frame.text,original)
        self.assertEqual(engine.stats["fast"],1)
        self.assertEqual(engine._infer.call_args.args[0].shape,(19,74,3))
        row.hit=False
        self.assertEqual(reader.read_bonds(frame,"preparation")[0],"原生")
        engine._infer.assert_called_once()

    def test_uncertain_or_changed_detection_keeps_native(self):
        for fault in ("ambiguous","duplicate","low","misplaced","shape","configuration","invalid-name"):
            with self.subTest(fault=fault):
                reader,engine,frame,row=self.fixture()
                first=row.filtered_results[0]
                if fault=="ambiguous":
                    reader.bonds["灵巧"].append(("other",{}))
                elif fault=="duplicate":
                    row.filtered_results.append(deepcopy(first))
                elif fault=="low":
                    first.score=.949
                elif fault=="misplaced":
                    first.box[1]=99
                elif fault=="configuration":
                    frame.data.return_value["recognition"]["param"]["roi_offset"][0]=-9
                elif fault=="shape":
                    frame.image=frame.image[:-1]
                else:
                    first.text="123"
                self.assertEqual(reader.read_bonds(frame,"preparation"),("原生","原生"))
                engine._infer.assert_not_called()
                self.assertEqual(frame.text.call_count,2)

    def test_disagreement_failure_and_non_preparation(self):
        reader,engine,frame,_=self.fixture()
        for scene,leader in (("preparation",True),("bondDetail",False),("battle",False)):
            self.assertEqual(reader.read_bonds(frame,scene,leader=leader)[0],"原生")
        engine._infer.assert_not_called()
        engine._infer.return_value=("精准",.999)
        self.assertEqual(reader.read_bonds(frame,"preparation")[0],"原生")
        engine._infer.side_effect=ValueError("invalid output")
        self.assertEqual(reader.read_bonds(frame,"preparation")[0],"原生")
        self.assertTrue(engine.stats["disabled"])
        self.assertEqual(reader.read_bonds(frame,"preparation")[0],"原生")
        self.assertEqual(engine._infer.call_count,2)
        self.assertEqual(engine.stats["fast"],0)

    def test_skip_calibration_dumps_only_in_own_scope(self):
        native=Mock()
        capture=NS(save_board_sample=native)
        read=NS(save_board_sample=native)
        with patch.dict(sys.modules,{"harness.screen":NS(capture=capture,read=read)}):
            with self.assertRaisesRegex(RuntimeError,"interrupted"):
                with text.joint_observations():
                    read.save_board_sample(None,None)
                    native.assert_not_called()
                    self.assertIs(capture.save_board_sample,native)
                    raise RuntimeError("interrupted")
            self.assertIs(read.save_board_sample,native)
            other=Mock()
            read.save_board_sample=other
            with text.joint_observations():
                self.assertIs(read.save_board_sample,other)
            self.assertIs(read.save_board_sample,other)


def canonical(state):
    return json.dumps(state,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf8")


def compare(name,baseline,candidate):
    if canonical(baseline)!=canonical(candidate):
        sections={key for key in baseline if baseline[key]!=candidate.get(key)}
        raise AssertionError(f"Full state changed on {name}: {sorted(sections)}")


def benchmark(budget=None):
    if Path(sys.executable).resolve().parent!=KIT/"runtime":
        raise SystemExit("Use the selected ArkHarness runtime")
    sys.path.insert(0,str(KIT))
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2",
                      OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import Reader,CATALOG,read_screen
    from harness.screen.session import SessionRecognizers
    from ladder_performance import install_field_budget
    import ladder_vision

    class Passive(OfflineController):
        inputs=0
        captures=0
        def screencap(self):
            self.captures+=1
            return self.image
        def refuse(self,*args):
            self.inputs+=1
            return False
        click=touch_down=touch_move=touch_up=swipe=press_key=refuse

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    hook=ladder_vision.install()
    resource=Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctl=Passive(np.zeros((1080,1920,3),dtype=np.uint8))
    assert ctl.set_screenshot_target_long_side(1280) and ctl.post_connection().wait().succeeded
    tasker=Tasker()
    assert tasker.bind(resource,ctl)
    tasker.screen_recognizers=SessionRecognizers(resource)
    start=perf_counter()
    if budget=="native4":
        assert text.warm_joint(tasker)==dict(shopWarm=True,nativeTextWarm=True)
    elif budget=="native3":
        assert text.warm(tasker) and text.warm(tasker,tutorial=True)
    elif budget!="reference":
        assert text.warm(tasker)
    if budget in (None,"tuned"):
        engine=text.attach(tasker,KIT)
        assert engine is not None
    else:
        engine=NS(stats=dict(checked=0,fast=0,disabled=False))
    warm_ms=round(1000*(perf_counter()-start),2)
    paths=("native","optimized")
    readers={p:Reader(CATALOG,read_json(KIT/"calib/slots.json")) for p in paths}
    if budget in (None,"tuned"):
        assert install_bonds(readers["optimized"],engine)
    assert not getattr(readers["native"].read_bonds,"_desktop_text",False)
    images={}
    for name in SCENES:
        with Image.open(ROOT/f".runtime/trial10/joint034-{name}.png") as src:
            assert src.size==(1920,1080)
            images[name]=np.asarray(src.convert("RGB"))[:,:,::-1].copy()
    assert len({sha256(v).hexdigest() for v in images.values()})==len(images)

    def run(name,path):
        ctl.image=images[name]
        prev=engine.stats.copy()
        captures=ctl.captures
        start,cpu=perf_counter(),process_time()
        view=read_screen(tasker,readers[path])
        wall_ms,cpu_ms=1000*(perf_counter()-start),1000*(process_time()-cpu)
        stats={k:engine.stats[k]-prev[k] for k in ("checked","fast")}
        stats.update(wallMs=round(wall_ms,3),cpuMs=round(cpu_ms,3),captures=ctl.captures-captures)
        assert not engine.stats["disabled"] and ctl.inputs==0 and stats["captures"]>=1
        own=view["self"]
        observed=(view["match"]["round"],own["deployCount"],own["funds"],len(own["bonds"] or []))
        assert view["config"]["modeId"]=="mode_multi_funny" and view["match"]["stageId"]=="act3autochess_m01"
        assert observed==SCENES[name],(name,observed)
        if path=="native" or not observed[-1]:
            assert stats["checked"]==stats["fast"]==0,(name,stats)
        else:
            assert 0<stats["fast"]<=stats["checked"]<=observed[-1],(name,stats)
        return view,stats

    samples=[]
    references={}
    try:
        with text.joint_observations():
            if budget:
                import psutil
                proc=psutil.Process()
                path="optimized" if budget=="tuned" else "native"
                if path=="native":
                    assert not hasattr(tasker,"desktop_text")
                references={name:run(name,path)[0] for name in SCENES}
                peak=proc.memory_info().private
                for _ in range(3):
                    for name in SCENES:
                        state,timing=run(name,path)
                        compare(name,references[name],state)
                        peak=max(peak,proc.memory_info().private)
                        samples.append(dict(name=name,**timing))
                return dict(variant=budget,offline=True,deviceInputs=ctl.inputs,threads=proc.num_threads(),
                            warmMs=warm_ms,sampledPeakPrivateMiB=round(peak/(1024**2),1),
                            privateMiB=round(proc.memory_info().private/(1024**2),1),samples=samples,
                            states={n:sha256(canonical(s)).hexdigest() for n,s in references.items()})
            for name in SCENES:
                baseline,_=run(name,"native")
                other,_=run(name,"optimized")
                compare(name,baseline,other)
                references[name]=baseline
            for order in (paths,paths[::-1],paths[::-1],paths):
                for name in SCENES:
                    pair=dict(name=name,first=order[0])
                    for path in order:
                        state,pair[path]=run(name,path)
                        compare(name,references[name],state)
                    assert pair["native"]["captures"]==pair["optimized"]["captures"]
                    samples.append(pair)
                print("paired reads",len(samples),flush=True)
    finally:
        hook.uninstall()
    assert ctl.inputs==0
    def summary(rows):
        out=dict(pairs=len(rows),checked=sum(r["optimized"]["checked"] for r in rows),
                 fast=sum(r["optimized"]["fast"] for r in rows))
        for path in paths:
            out[path]={}
            for k in ("wallMs","cpuMs"):
                vals=[r[path][k] for r in rows]
                out[path][k]=dict(median=round(median(vals),3),total=round(sum(vals),3))
        return out
    report=dict(offline=True,deviceInputs=0,realLiveTest=False,resize="Maa 1920x1080 -> 1280x720",
                scene="joint preparation",warmupExcluded=2*len(images),distinctImages=len(images),
                equivalence="Entire canonical read_screen output, including unread fields; no fields excluded",
                measured="Maa offline capture and full screen read; excludes emulator, input, model decisions and network",
                samples=samples,overall=summary(samples),
                withBonds=summary([s for s in samples if SCENES[s["name"]][-1]]),
                noBonds=summary([s for s in samples if not SCENES[s["name"]][-1]]),
                frames={n:dict(inputSha256=sha256(images[n]).hexdigest(),
                               stateSha256=sha256(canonical(state)).hexdigest(),
                               round=state["match"]["round"],funds=state["self"]["funds"],
                               deployed=state["self"]["deployCount"],bonds=state["self"]["bonds"],
                               timings=summary([s for s in samples if s["name"]==n]))
                        for n,state in references.items()})
    dest=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment049"))/"bond-text"
    dest.mkdir(exist_ok=True,parents=True)
    target=dest/("source.json" if ROOT==APP else "bundle.json")
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(target,report["overall"],report["withBonds"])


if __name__=="__main__":
    if sys.argv[1:] in (["--reference"],["--tuned"],["--lean"],["--native3"],["--native4"]):
        label=sys.argv[1][2:]
        sys.argv=sys.argv[:1]
        print(json.dumps(benchmark(label)))
    elif sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        benchmark()
    else:
        unittest.main()
