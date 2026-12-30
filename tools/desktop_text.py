"""Native model warm-up for joint play and verified tutorial text recognition."""
from contextlib import contextmanager
from hashlib import sha256
import os

_KEYS="b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d"
_MODEL="7dcf6298d77d2a6eb44c1ebeed990826ca895a9c68d955a3eace00763d052949"
# A disagreement must go to the original reader, including unrecognised digits.
_TUTORIAL={
    (128,16,115,39):("入门协议",),
    (140,16,94,35):("入门协议",),
    (443,21,74,24):("回合1",),
    (791,20,43,28):("25",),
    (591,12,112,33):("休息一下","开始作战"),
    (1164,97,84,34):("准备就绪",),
    (1091,372,189,36):("剩余可放置角色：8","剩余可放置角色：7"),
    (1246,371,28,36):("8","7"),
    (589,113,24,22):("炎",),
    (653,113,55,22):("坚守",),
}
# Only these two tutorial paragraphs can use a byte-identical prior crop. No
# dialog buttons, price, warning, action receipt or round information is reused.
_PARAGRAPHS={(213,61,732,118),(213,488,732,118)}


def _linear(image,width):
    """8-bit BGR linear resize with half-pixel centres and 11-bit coefficients."""
    import numpy as np
    h,w=image.shape[:2]
    def axis(n,d):
        v=((np.arange(d)+.5)*(n/d)-.5).astype(np.float32)
        s=np.floor(v).astype(np.int32)
        return s.clip(0,n-1),(s+1).clip(0,n-1),np.rint((v-s)*2048).astype(np.int32)
    x,x1,fx=axis(w,width)
    y,y1,fy=axis(h,48)
    mid=(image[:,x]*(2048-fx[:,None])+image[:,x1]*fx[:,None])>>4
    a=(mid[y]*(2048-fy[:,None,None]))>>16
    b=(mid[y1]*fy[:,None,None])>>16
    return ((a+b+2)>>2).astype(np.uint8)


class Text:
    def __init__(self,kit):
        import onnxruntime as ort
        folder=kit/"resource/model/ocr"
        raw=(folder/"keys.txt").read_bytes()
        path=folder/"rec.onnx"
        if sha256(raw).hexdigest()!=_KEYS or sha256(path.read_bytes()).hexdigest()!=_MODEL:
            raise ValueError("unverified OCR model")
        self.keys=[""]+raw.decode("utf8").splitlines()+[" "]
        options=ort.SessionOptions()
        options.intra_op_num_threads=4
        options.inter_op_num_threads=1
        options.add_session_config_entry("session.intra_op.allow_spinning","0")
        options.add_session_config_entry("session.inter_op.allow_spinning","0")
        self.session=ort.InferenceSession(str(path),options,providers=["CPUExecutionProvider"])
        self.paragraphs={}
        self.stats=dict(fast=0,checked=0,paragraphHits=0,disabled=False)
        # Pay the first inference cost before a gesture or its confirmation.
        import numpy as np
        self._infer(np.zeros((24,74,3),dtype=np.uint8))

    def _infer(self,crop):
        import numpy as np
        h,w=crop.shape[:2]
        width=(w*48+h-1)//h
        if not 1<=width<=320:
            return None
        entry=np.full((48,320,3),127,dtype=np.uint8)
        entry[:,:width]=_linear(crop,width)
        tensor=entry.transpose(2,0,1)[None].astype(np.float32)/127.5-1
        result=self.session.run(None,{"x":tensor})[0]
        if result.shape!=(1,40,len(self.keys)):
            raise ValueError("unverified OCR output")
        scores=result[0]
        ids=scores.argmax(axis=1)
        keep=np.where((ids!=np.r_[0,ids[:-1]])&(ids!=0))[0]
        if not len(keep):
            return None
        score=float(scores[keep,ids[keep]].mean())
        if not .99<=score<=1:
            return None
        return "".join(self.keys[k]for k in ids[keep]),round(score,6)

    def line(self,image,area,expected):
        if self.stats["disabled"] or getattr(image,"shape",None)!=(720,1280,3) or image.dtype!="uint8":
            return None
        x,y,w,h=area
        if min(x,y)<0 or min(w,h)<=0 or x+w>1280 or y+h>720:
            return None
        self.stats["checked"]+=1
        try:
            result=self._infer(image[y:y+h,x:x+w])
        except Exception:
            self.stats["disabled"]=True
            return None
        if result and result[0] in expected:
            self.stats["fast"]+=1
            return result
        return None

    def tutorial(self,image,area,single,native):
        from maa.define import OCRResult
        if single and area in _TUTORIAL:
            r=self.line(image,area,_TUTORIAL[area])
            if r:
                return [OCRResult(box=list(area),text=r[0],score=r[1])]
        if not single and area in _PARAGRAPHS and image.shape==(720,1280,3) and image.dtype=="uint8":
            x,y,w,h=area
            raw=image[y:y+h,x:x+w].tobytes()
            previous=self.paragraphs.pop(area,None)
            if previous and raw==previous[0]:
                self.stats["paragraphHits"]+=1
                self.paragraphs[area]=previous
                return [OCRResult(box=list(box),score=score,text=text) for box,score,text in previous[1]]
            rows=native()
            if 0<len(rows)<=8 and all(.90<=row.score<=1 for row in rows):
                self.paragraphs[area]=raw,tuple((tuple(row.box),row.score,row.text) for row in rows)
            return rows
        return native()


def attach(tasker,kit):
    """One attempt per tasker. Any unsupported installation keeps native OCR."""
    if not hasattr(tasker,"desktop_text"):
        try:
            tasker.desktop_text=Text(kit)
        except Exception:
            tasker.desktop_text=None
    return tasker.desktop_text


@contextmanager
def probe_ocr(tasker):
    """Overlap only the probe's local catalog read with Maa's async blank OCR."""
    from contextlib import suppress
    import numpy as np
    from maa.pipeline import JOCR
    config=_ocr_config(4)
    if any(k in os.environ for k in config):
        yield
        return
    job=None
    try:
        # The warm-up is optional. Neither a failed nor an uninspected task
        # supplies recognition evidence. Reader errors must still propagate.
        with suppress(Exception):
            os.environ.update(config)
            blank=np.zeros((96,96,3),dtype=np.uint8)
            job=tasker.post_recognition("OCR",JOCR(roi=[0,0,64,48],only_rec=True),blank)
        try:
            yield
        finally:
            if job is not None:
                with suppress(Exception):
                    job.wait()
    finally:
        for key,value in config.items():
            if os.environ.get(key)==value:
                os.environ.pop(key)


def _ocr_config(threads):
    return dict(ORT_LOAD_CONFIG_FROM_MODEL="1",ORT_INTRA_OP_NUM_THREADS=str(threads),ORT_INTER_OP_NUM_THREADS="1")


def _warm_blank(tasker, kind, params, config):
    import numpy as np
    if "ORT_LOAD_CONFIG_FROM_MODEL" in os.environ or any(k in os.environ for k in config):
        return False
    blank = np.zeros((96, 96, 3), dtype=np.uint8)
    try:
        os.environ.update(config)
        detail = tasker.post_recognition(kind, params, blank).wait().get()
    finally:
        for key, value in config.items():
            if os.environ.get(key) == value:
                os.environ.pop(key)
    return bool(detail and len(detail.nodes) == 1 and detail.nodes[0].recognition)


def warm(tasker,*,tutorial=False,ocr_threads=3):
    """Initialize just the intended native model on the single-game worker.

    Maa builds its model session lazily on the first recognition. Do this
    before starting the loop. Never change settings for another model or use
    a controller capture as a warm-up. Respect inherited custom settings.
    """
    from maa.pipeline import JOCR,JNeuralNetworkClassify
    config={"ORT_INTRA_OP_NUM_THREADS":"1"}
    if tutorial:
        if type(ocr_threads) is not int or ocr_threads not in (3,4):
            return False
        config=_ocr_config(ocr_threads)
    try:
        if tutorial:
            kind="OCR"
            params=JOCR(roi=[0,0,64,48],only_rec=True)
        else:
            kind="NeuralNetworkClassify"
            node=tasker.screen_recognizers.resource.get_node_data("Shop.Face")["recognition"]
            p=node["param"]
            if (node["type"]!=kind or p["model"]!="shop_faces.onnx" or not p["labels"]
                    or p["labels"][0]!="background"):
                return False
            params=JNeuralNetworkClassify(model=p["model"],labels=p["labels"],expected=[0],roi=[0,0,64,64])
        return _warm_blank(tasker, kind, params, config)
    except Exception:
        # Optional optimization. The ordinary scene reader remains authoritative.
        return False


def _warm_pc_digits(tasker):
    # The PC provider initializes another native OCR pool on the first
    # countdown read. Load it on blank pixels with its own thread limit.
    try:
        from maa.pipeline import JOCR
        node = tasker.screen_recognizers.resource.get_node_data("Screen.PrepSeconds")
        rec = node["recognition"]
        if (rec["type"] != "OCR" or rec["param"]["model"] != "digits"
                or rec["param"]["only_rec"] is not True):
            return False
        params = JOCR(roi=[0, 0, 64, 48], only_rec=True, model="digits")
        return _warm_blank(tasker, "OCR", params, _ocr_config(1))
    except Exception:
        return False


def warm_joint(tasker, *, pc=False):
    """Warm the worker's native models without retaining any OCR evidence."""
    result = dict(shopWarm=warm(tasker), nativeTextWarm=warm(tasker, tutorial=True, ocr_threads=4))
    if pc is True:
        result["nativeDigitsWarm"] = result["nativeTextWarm"] and _warm_pc_digits(tasker)
    return result


@contextmanager
def joint_observations():
    """Skip the kit's separate full-screen calibration dump for one worker.

    Sample.EmptyBoard is consulted only to write samples/empty-board/*.png.
    The desktop's optional per-cell evidence uses its own BoardRead observer.
    """
    from harness.screen import capture,read
    original=read.save_board_sample
    if original is not capture.save_board_sample:
        yield
        return
    def skip(frame,stage_id):
        return None
    read.save_board_sample=skip
    try:
        yield
    finally:
        if read.save_board_sample is skip:
            read.save_board_sample=original
