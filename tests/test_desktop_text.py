"""Maa reference comparisons for the introductory guide. No game or input."""
from pathlib import Path
from types import SimpleNamespace as NS
import json
import os
import sys
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path[:0]=[str(APP/"tools"),str(KIT)]
import desktop_text as fast


def fake():
    engine=object.__new__(fast.Text)
    engine.paragraphs={}
    engine.stats=dict(fast=0,checked=0,paragraphHits=0,disabled=False)
    return engine


class TextTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.image=np.zeros((720,1280,3),dtype=np.uint8)
        self.e=fake()

    def test_conflict_low_score_and_broken_engine_use_native(self):
        r=(443,21,74,24)
        self.e._infer=Mock(side_effect=[("回合3",.999),None,ValueError("fault")])
        for _ in range(4):
            self.assertEqual(self.e.tutorial(self.image,r,True,lambda:["original"]),["original"])
        self.assertTrue(self.e.stats["disabled"])
        self.assertEqual(self.e._infer.call_count,3)

    def test_no_price_warning_clock_input_or_dialog_cache(self):
        self.e._infer=Mock()
        original=Mock(return_value=[])
        for r in [(1002,522,24,21),(1185,512,42,35),(290,274,708,96),(1096,21,101,54),
                  (1113,626,151,49),(22,657,191,51)]:
            for flag in (False,True):
                self.assertEqual(self.e.tutorial(self.image,r,flag,original),[])
        self.e._infer.assert_not_called()
        self.assertEqual(original.call_count,12)

    def test_text_requires_known_roi_expected_label_and_unchanged_size(self):
        from maa.define import OCRResult
        self.e._infer=Mock(return_value=("回合1",.9997))
        r=(443,21,74,24)
        original=Mock(return_value=[])
        record,=self.e.tutorial(self.image,r,True,original)
        self.assertIsInstance(record,OCRResult)
        self.assertEqual((record.text,record.score,list(record.box)),("回合1",.9997,list(r)))
        self.assertFalse(self.e.tutorial(self.image[:710],r,True,original))
        self.assertFalse(self.e.tutorial(self.image,(441,*r[1:]),True,original))

    def test_unchanged_explanation_only_and_no_shared_output(self):
        area=(213,61,732,118)
        values=[NS(box=[221,67,550,50],score=.99,text="讲解")]
        original=Mock(return_value=values)
        self.e.tutorial(self.image,area,False,original)
        values[0].box[0]=300
        self.image[3,3]=10
        self.assertEqual(self.e.tutorial(self.image,area,False,original)[0].box[0],221)
        self.image[178,944,2]=1
        self.e.tutorial(self.image,area,False,original)
        self.assertEqual(original.call_count,2)
        self.assertEqual(self.e.stats["paragraphHits"],1)

    def test_model_failure_latched_per_task(self):
        with patch.object(fast,"Text",side_effect=ValueError) as begin:
            owner=NS()
            for _ in range(2):
                self.assertIsNone(fast.attach(owner,KIT))
            self.assertEqual(begin.call_count,1)

    def test_warmup_only_changes_the_worker_during_recognition(self):
        keys=("ORT_LOAD_CONFIG_FROM_MODEL","ORT_INTRA_OP_NUM_THREADS","ORT_INTER_OP_NUM_THREADS")
        port=Mock()
        port.screen_recognizers.resource.get_node_data.return_value=dict(recognition=dict(
            type="NeuralNetworkClassify",param=dict(model="shop_faces.onnx",labels=["background","item"])))
        captured=[]
        def recorded(kind,params,frame):
            self.assertFalse(frame.any())
            captured.append([kind]+[os.environ.get(k) for k in keys])
            return NS(wait=lambda:NS(get=lambda:NS(nodes=[NS(recognition=True)])))
        port.post_recognition.side_effect=recorded
        with patch.dict(os.environ):
            for k in keys:
                os.environ.pop(k,None)
            self.assertTrue(fast.warm(port))
            self.assertFalse(any(k in os.environ for k in keys))
            self.assertTrue(fast.warm(port,tutorial=True))
            self.assertEqual(captured,[["NeuralNetworkClassify",None,"1",None],["OCR","1","3","1"]])
            self.assertFalse(any(k in os.environ for k in keys))
            if hasattr(fast,"warm_joint"):
                with patch.object(fast,"attach",side_effect=AssertionError("Second session")):
                    self.assertEqual(fast.warm_joint(port),dict(shopWarm=True,nativeTextWarm=True))
                joint_threads="4" if (APP/"tools/desktop_prep_link.py").exists() else "3"
                self.assertEqual(captured[2:], [captured[0],["OCR","1",joint_threads,"1"]])
                self.assertFalse(any(k in os.environ for k in keys))
            port.post_recognition.side_effect=RuntimeError("failure")
            self.assertFalse(fast.warm(port,tutorial=True))
            self.assertFalse(any(k in os.environ for k in keys))
            port.post_recognition.reset_mock()
            os.environ[keys[1]]="7"
            self.assertFalse(fast.warm(port))
            self.assertFalse(fast.warm(port,tutorial=True))
            port.post_recognition.assert_not_called()
            self.assertEqual(os.environ[keys[1]],"7")
        port.controller.post_screencap.assert_not_called()

    def test_only_stop_debug_sampling_temporarily(self):
        from harness.screen import read,capture
        original=read.save_board_sample
        self.assertIs(original,capture.save_board_sample)
        with self.assertRaisesRegex(ValueError,"stopped"):
            with fast.joint_observations():
                self.assertIsNot(read.save_board_sample,original)
                self.assertIs(capture.save_board_sample,original)
                frame=Mock()
                read.save_board_sample(frame,"act3autochess_m01")
                frame.hit.assert_not_called()
                raise ValueError("stopped")
        self.assertIs(original,read.save_board_sample)


def frames():
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from harness.screen.native import OfflineController
    from harness.screen import capture
    import desktop_course as course
    import desktop_lesson_board as board
    import numpy as np
    from PIL import Image
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    capture.configure_tasker("")
    ctl=OfflineController(np.zeros((720,1280,3),dtype=np.uint8))
    assert ctl.set_screenshot_target_long_side(1280) and ctl.post_connection().wait().succeeded
    tasker=capture.load_ocr(ctl,KIT/"resource")
    assert fast.warm(tasker,tutorial=True)
    engine=fast.attach(tasker,KIT)
    assert engine is not None
    counts={}
    total=replaced=0
    max_delta=0
    for prefix in ("training034-","joint034-"):
        counts[prefix]=0
        for file in sorted((ROOT/".runtime/trial10").glob(prefix+"*.png")):
            with Image.open(file) as src:
                if src.width*9!=src.height*16:
                    continue
                ctl.image=np.asarray(src.convert("RGB"))[:,:,::-1].copy()
            counts[prefix]+=1
            image=ctl.post_screencap().wait().get()
            tasker.desktop_text=None
            native=course.frame_ocr(tasker,image)
            info=course.training.inspect(image,native)
            page=course.identify(image,native,info,0)
            milestone=board.milestone(page.obs,image,native)
            tasker.desktop_text=engine
            current=course.frame_ocr(tasker,image)
            keys=set()
            def checked(area,single):
                nonlocal total,replaced,max_delta
                key=tuple(area),single
                before=engine.stats["fast"]
                actual=current(area,single)
                expected=native(area,single)
                if key not in keys:
                    keys.add(key)
                    total+=1
                    replaced+=int(engine.stats["fast"]>before)
                assert len(actual)==len(expected),(file.name,key)
                for a,b in zip(actual,expected):
                    assert a.text==b.text and list(a.box)==list(b.box),(file.name,key,a,b)
                    error=abs(a.score-b.score)
                    assert error<.00005,(file.name,key,a,b)
                    max_delta=max(max_delta,error)
                return actual
            info2=course.training.inspect(image,checked)
            page2=course.identify(image,checked,info2,0)
            milestone2=board.milestone(page2.obs,image,checked)
            assert info==info2 and page==page2 and milestone2==milestone,file.name
    assert counts=={"training034-":54,"joint034-":59}
    assert not engine.stats["disabled"] and replaced>10
    return dict(offline=True,deviceInputs=0,distinct=counts,observations=total,accelerated=replaced,
                wrongText=0,wrongBox=0,wrongDecision=0,maxScoreDelta=round(max_delta,8),stats=engine.stats)


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                          MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",OMP_WAIT_POLICY="PASSIVE",
                          KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
        os.chdir(KIT)
        doc=frames()
        out=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment048"))/"text"
        out.mkdir(parents=True,exist_ok=True)
        (out/("source.json" if APP==ROOT else "bundle.json")).write_text(json.dumps(doc,indent=2)+"\n",encoding="utf8")
        print(doc)
    else:
        unittest.main()
