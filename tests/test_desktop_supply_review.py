"""Synthetic metadata and historical read-only review. Never connects to ADB."""
from hashlib import sha256
import base64
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0,str(APP/"tools"))
import desktop_supply_review as review
import desktop_supply_capture as capture
import desktop_supply_scene as scene

SID="2e671cc1ef09472b96a7da3bfb159996"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        redirected=patch.object(review,"ROOT",root)
        redirected.start()
        self.addCleanup(redirected.stop)
        self.folder=root/"runs/desktop/supply-samples"/SID
        self.folder.mkdir(parents=True)
        self.lines=[]
        self.info=dict(readOnly=True,deviceInputs=0,finished=True,reads=4,recorded=4,saved=3,
                       verifiedLive=False,elapsedMs=2011,bytes=3)
        for i,num in enumerate((0,0,1,2)):
            name=f"frame-{num:03d}.png"
            data=bytes([num%2])
            (self.folder/name).write_bytes(data)
            self.lines.append(dict(index=i+1,file=name,startMs=500*i,readMs=500*i+20,
                                   size=[1280,720],sha256=sha256(data).hexdigest()))
        self.save()

    def save(self):
        (self.folder/"sample.json").write_text(json.dumps(self.info))
        (self.folder/"frames.jsonl").write_text("".join(json.dumps(r)+"\n" for r in self.lines))

    def test_listing_reads_only_metadata(self):
        with patch.object(review,"image_bytes",side_effect=AssertionError), \
             patch.object(review,"offline_reader",side_effect=AssertionError):
            self.assertTrue(review.listing()["samples"][0]["valid"])
        path,info,rows=review.manifest(SID)
        self.assertEqual(path,self.folder)
        self.assertFalse(info["partial"])
        self.assertEqual([r["index"] for r in rows],[1,3,4])
        self.assertEqual(rows[2]["sha256"],rows[0]["sha256"])

    def test_legacy_discarded_read_and_064_exact_count(self):
        self.info.pop("recorded")
        self.info["reads"]=5
        self.save()
        self.assertTrue(review.manifest(SID)[1]["partial"])
        self.info["recorded"]=5
        self.save()
        self.assertFalse(review.listing()["samples"][0]["valid"])
        with self.assertRaises(review.Invalid):
            review.manifest(SID)

    def test_unsupported_filesystem_date_does_not_hide_sessions(self):
        with patch.object(review,"datetime") as clock:
            for problem in (OSError,OverflowError,ValueError):
                clock.fromtimestamp.side_effect=problem
                result,=review.listing()["samples"]
                self.assertTrue(result["valid"])
                self.assertEqual(result["created"],"日期未知")

    def test_changed_timeline_on_same_image(self):
        name,digest=self.lines[0]["file"],self.lines[0]["sha256"]
        original=review.listing()["samples"][0]["manifestSha"]
        def edit(_):
            self.lines[1]["readMs"]+=1
            self.save()
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(
                review,"checked_pixels",side_effect=edit):
            with self.assertRaises(review.Invalid):
                review.preview(SID,name,digest)
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(review,"checked_pixels"):
            current=review.preview(SID,name,digest)
            self.assertNotEqual(current["manifestSha"],original)
            self.assertEqual(current["manifestSha"],review.listing()["samples"][0]["manifestSha"])

    def test_malformed_counts_and_foreign_sessions(self):
        for field,wrong in (("readOnly",False),("verifiedLive",True),("deviceInputs",False),("deviceInputs",1),
                            ("elapsedMs",100),("bytes",2),("reads",6),("saved",4),("finished",False)):
            with self.subTest(field=field),patch.dict(self.info,{field:wrong}):
                self.save()
                with self.assertRaises(review.Invalid):
                    review.manifest(SID)
        for bad in ("../"+SID, SID+"/x", "C:\\test",SID.upper(),"X"*32):
            with self.assertRaises(review.Invalid):
                review.manifest(bad)

    def test_bad_order_clock_and_size(self):
        for field,wrong in (("readMs",10),("index",True),("index",9),("file","../frame-001.png"),
                            ("file","frame-002.png"),("startMs",45000),("startMs",666),
                            ("size",[1920,1080]),("size",[1280,771]),("sha256","0")):
            with self.subTest(field=field),patch.dict(self.lines[2],{field:wrong}):
                self.save()
                with self.assertRaises(review.Invalid):
                    review.manifest(SID)

    def test_missing_extra_reused_or_changed_files(self):
        first=self.folder/"frame-000.png"
        path=self.folder/"frame-003.png"
        path.write_bytes(b"-")
        with self.assertRaises(review.Invalid):
            review.manifest(SID)
        path.unlink()
        first.write_bytes(b"Q")
        with patch.object(capture,"validated_size",return_value=[1280,720]):
            with self.assertRaises(review.Invalid):
                review.preview(SID,first.name,self.lines[0]["sha256"])
        first.unlink()
        with self.assertRaises(OSError):
            review.manifest(SID)

    def test_image_requests_require_exact_digest(self):
        name,digest=self.lines[0]["file"],self.lines[0]["sha256"]
        for file,sha in ((name,"0"*64),("../"+name,digest),("frame-001.png",digest),(name,"")):
            with self.assertRaises(review.Invalid):
                review.preview(SID,file,sha)
        with patch.object(capture,"validated_size",return_value=[1280,720]),patch.object(review,"checked_pixels"):
            value=review.preview(SID,name,digest)
            self.assertEqual(base64.b64decode(value["png"]),b"\0")

    def test_keyframes_retain_transitions_and_endpoints(self):
        seq=[b"a"]*41+[b"z"]*49
        picked=review.keyframes(seq)
        self.assertEqual(len(picked),14)
        self.assertEqual(picked,sorted(set(picked)))
        self.assertTrue({0,40,41,89}.issubset(picked))
        self.assertEqual(review.keyframes([b"a",b"b"]),[0,1])


class SceneTests(unittest.TestCase):
    def setUp(self):
        flags=dict.fromkeys(scene.NODES,False)
        flags["Supply.Screen"]=True
        self.obs=dict(client="mumu",flags=flags,title="道具补给",fold="收起",screen="equipmentSelection",
                      cards=[dict(idx=i,name="A",id="item",tier=2,soldOut=i in (0,3)) for i in range(6)],
                      canClick=False,anchored=False,seconds=15,peerText="正在决策",confirmationPrompt=False)

    def test_conflicting_cues_cannot_grant_control(self):
        self.assertTrue(scene.classify(self.obs)["peerPositive"])
        for name in scene.BLOCKERS+("Screen.ReturnToDecision","Rest.Text","Screen.PrepHud"):
            with self.subTest(name=name),patch.dict(self.obs["flags"],{name:True}):
                result=scene.classify(self.obs)
                self.assertFalse(any(result[k] for k in
                    ("peerPositive","canClick","canReady","receiptVerified","confirmed")))

    def test_missing_turn_is_not_local(self):
        for change in (dict(peerText=""),dict(seconds=0),dict(seconds=True),dict(canClick=True),
                       dict(confirmationPrompt=True),dict(cards=self.obs["cards"][:5])):
            out=scene.classify(dict(self.obs,**change))
            self.assertFalse(out["peerPositive"])
            self.assertEqual(out["turn"],"unknown")
            self.assertFalse(out["canClick"] or out["canReady"] or out["confirmed"])


def replay():
    if not __debug__ or any(Path(m.__file__).resolve().parent!=APP/"tools" for m in (scene,capture,review)):
        raise RuntimeError("Wrong review runtime")
    sys.path.insert(0,str(ROOT/"tests"))
    import test_desktop_supply_capture as fixture
    images=[(ROOT/".runtime/trial10"/f"joint034-{tag}.png").read_bytes()
            for tag in ("r3","r3","pick","mid3","9check","4start")]
    clock=fixture.Clock()
    with TemporaryDirectory() as temp,patch.object(review,"ROOT",Path(temp)):
        folder=Path(temp)/"runs/desktop/supply-samples"/SID
        folder.mkdir(parents=True)
        queue=iter(images)
        def source(cmd):
            if cmd==capture.FOCUS:
                return fixture.WINDOW
            assert cmd==capture.FRAME
            return next(queue)
        def observe(row):
            if row["reads"]==len(images):
                clock.stopped=True
        status=fixture.run(folder,source,clock,observe)
        assert status["saved"]==5 and status["recorded"]==6, status
        data=review.analyze(SID)
        rows=data["frames"]
        assert data["reviewed"]==5 and data["partial"] is False
        assert [r["index"] for r in rows]==[1,3,4,5,6]
        assert [r["phase"] for r in rows]==["peer","peer","preparation","conflict","conflict"],rows
        assert [r["seconds"] for r in rows][:3]==[20,15,18]
        assert [r["taken"] for r in rows]==[[],[1,4],[],[],[]]
        for row in rows:
            op=review.preview(SID,row["file"],row["sha256"])
            assert base64.b64decode(op["png"])==images[row["index"]-1]
        # Replay timing is synthetic. No same-match or action assertion.
        report=dict(offline=True,deviceInputs=0,verifiedLive=False,receipt=False,syntheticTiming=True,frames=rows)
    out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT",ROOT/"runs/desktop/assessment064"))/"supply-review"
    out.mkdir(parents=True,exist_ok=True)
    label="source" if APP==ROOT else "bundle"
    (out/(label+".json")).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("PASS",label,"5 archived screens, synthetic sequence, no input")


if __name__=="__main__":
    if sys.argv[1:]==["--replay"]:
        replay()
    else:
        unittest.main()
