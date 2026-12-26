"""Negative unit cases and strict visual replay using only the 034 originals."""
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter, process_time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path.insert(0,str(APP/"tools"))
import desktop_bison_probe as probe


class ProbeTests(unittest.TestCase):
    def setUp(self):
        # Numerical model outputs only, no edited screenshots.
        self.cells={(10,4):(532,292),**{(1,k):(100+k,90) for k in range(18)}}
        self.m=NS(vocab=["<empty>","拜松","其他"],dirs=["RIGHT","LEFT","UP","DOWN"],
                  _crop=Mock(return_value=None),_scale=Mock(return_value=1.2),_logits=Mock())
        self.r=NS(cells=self.cells,centers=[(100+90*k,482) for k in range(10)],threshold=.8,model=self.m)
        self.pc=np.tile([.92,.04,.04],(31,1))
        self.pc[[10,29,30]]=[.001,.94,.059]
        self.pd=np.tile([.997,.001,.001,.001],(31,1))
        self.pt=np.zeros((31,12))
        self.pt[:,0]=1
        self.m._logits.return_value=(self.pc,self.pd,self.pt)

    def result(self):
        return probe._scores(self.r,None,None,False,{k:1/1.2 for k in self.cells})

    def test_no_score_search(self):
        self.assertTrue(self.result())
        self.assertEqual(self.m._logits.call_count,1)
        self.assertEqual(self.m._crop.call_count,31)
        self.assertEqual(self.m._crop.call_args_list[10].args,(None,532,292,1/1.2))
        self.assertEqual(self.m._crop.call_args_list[29].args,(None,532,292,1.2))
        self.pc[10]=[.0001,.7999,.20]
        self.assertIsNone(self.result())

    def test_identity_direction_and_tier_disagreement(self):
        self.pc[29]=[.01,.11,.88]
        self.assertIsNone(self.result())
        self.pc[29]=[.01,.72,.27]
        self.pc[30]=[.01,.35,.64]
        self.assertIsNone(self.result())
        self.pc[30]=[.01,.62,.37]
        for row in (10,29,30):
            self.pd[row]=[.10,.90,0.,0.]
            self.assertIsNone(self.result())
            self.pd[row]=[.99,.01,0.,0.]
            self.pt[row,0]=0.
            self.pt[row,6]=1.
            self.assertIsNone(self.result())
            self.pt[row,0]=1.
            self.pt[row,6]=0.

    def test_ambiguity_at_any_other_slot_blocks(self):
        for i in range(29):
            if i!=10:
                self.pc[i]=[.7999,.1001,.10]
                self.assertIsNone(self.result(),i)
                self.pc[i]=[.92,.04,.04]
        self.pc[4]=[.001,.97,.029]
        self.assertIsNone(self.result())

    def test_bad_data_cannot_look_empty(self):
        self.pc[1,0]=np.nan
        self.assertIsNone(self.result())
        self.pc[1]=[1.,1.,0.]
        self.assertIsNone(self.result())
        self.assertIsNone(probe.inspect(self.r,None,probe.BEFORE))
        self.assertIsNone(probe.inspect(self.r,None,"battle_transition"))


def benchmark(reader, images):
    # All files are already decoded and ONNX warmed. Model threads capped at 2.
    samples={k:[] for k in images}
    cpu={k:0. for k in images}
    for _ in range(20):
        for k,(image,case) in images.items():
            start,cpu0=perf_counter(),process_time()
            value=probe.inspect(reader,image,case["phase"],allow_marker=True)
            cpu[k]+=1000*(process_time()-cpu0)
            samples[k].append(1000*(perf_counter()-start))
            assert value==case
    return {k:dict(samples=len(v),p50Ms=round(median(v),3),p95Ms=round(sorted(v)[18],3),
                   meanProcessCpuMs=round(cpu[k]/len(v),3)) for k,v in samples.items()}


def replay_one(reader, native):
    from desktop_probe import decode_frame
    from desktop_lesson_board import _chip, _appearance
    from PIL import Image
    cases,images,counts={},{},{}
    controller=None
    for prefix in ("training034-","joint034-"):
        counts[prefix]=0
        for file in sorted((ROOT/".runtime/trial10").glob(prefix+"*.png")):
            with Image.open(file) as src:
                if src.width*9!=src.height*16:
                    continue
                if native:
                    raw=np.asarray(src.convert("RGB"))[:,:,::-1].copy()
            counts[prefix]+=1
            if native:
                from harness.screen.native import OfflineController
                if controller is None:
                    controller=OfflineController(raw)
                    assert controller.set_screenshot_target_long_side(1280)
                    assert controller.post_connection().wait().succeeded
                controller.image=raw
                image=controller.post_screencap().wait().get().copy()
                assert image.shape==(720,1280,3)
            else:
                image=decode_frame(file)
            digest=sha256(image).hexdigest()
            # Try BOTH readings on every eligible file, independent of the
            # expected phase, tag, file name, round classifier and OCR.
            for phase in (probe.BEFORE,probe.AFTER):
                result=probe.inspect(reader,image,phase,allow_marker=True)
                if result is None:
                    continue
                assert file.stem not in cases
                assert result["frame"]==digest and result["phase"]==phase
                strict=probe.inspect(reader,image,phase)
                assert strict==(result if result["tile"] else None)
                cases[file.stem]=result
                images[file.stem]=(image,result)
            assert sha256(image).hexdigest()==digest
    assert counts=={"training034-":54,"joint034-":59},counts
    assert set(cases)=={"training034-"+k for k in ("f40","f41","f42","drag")},cases
    raw_scores=({"f40":.8052,"f41":.7317,"f42":.8069,"drag":.2915} if native else
                {"f40":.7000,"f41":.6498,"f42":.6730,"drag":.2662})
    for k,original in raw_scores.items():
        result=cases["training034-"+k]
        assert result["score"]>=.8 and abs(result["raw"]["score"]-original)<.0002
        assert result["otherEmptyMin"]>=.8 and result["tierScore"]>=.8
        assert result["targetEmpty"]<=.2 and result["sourceSlot"]==9
        assert result["tile"]==(None if k=="f41" else (10,4))
        assert result["phase"]==(probe.AFTER if k=="drag" else probe.BEFORE)
    image,after=images["training034-drag"]
    assert abs(after["corrected"]["score"]-(.8251 if native else .7485))<.0002
    assert after["facing"]=="RIGHT" and after["facingScore"]>.99
    windows={tile:image[y-56:y-18,x-20:x+24].mean(2,dtype=np.float32)
             for tile,(x,y) in reader.cells.items()}
    matches=[]
    for k in ("f40","f42"):
        face=_chip(images["training034-"+k][0],reader.centers[9])
        hit=_appearance(face,windows)
        assert hit and hit["unique"] and hit["tile"]==after["tile"],hit
        matches.append(hit)
    return dict(decoder="Maa OfflineController target long side 1280" if native else "PIL bilinear",
                counts=counts,evidence=cases,appearance=matches,timing=benchmark(reader,images))


def replay():
    if Path(sys.executable).resolve().parent!=KIT/"runtime":
        raise SystemExit("Use the selected ArkHarness portable Python")
    sys.path.insert(0,str(KIT))
    os.environ["PATH"]=str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    from ladder_performance import install_field_budget
    install_field_budget(2)
    from desktop_tutorial_board import Reader, STAGE
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    reader=Reader(KIT)
    native=replay_one(reader,True)
    pil=replay_one(reader,False)
    assert native["counts"]==pil["counts"]
    report=dict(offline=True,deviceInputs=0,distinctFrames=sum(native["counts"].values()),
                testedBothPhases=True,otherFrames=109,otherHits=0,strictPromptFrames=2,
                waitingOnly=1,distinctAfterFrames=1,receipt=False,
                validatedStage=reader.model.is_validated(STAGE),threshold=reader.threshold,
                note="Only 034 calibration data. No independent positive test or second placement frame.",
                native=native,pil=pil,threads=2)
    folder=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment047"))/"bison"
    folder.mkdir(parents=True,exist_ok=True)
    file=folder/("source.json" if APP==ROOT else "bundle.json")
    file.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(file,native["timing"],pil["timing"])


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        replay()
    else:
        unittest.main()
