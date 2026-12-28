"""Synthetic local files only. No device, display, or private video needed."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tools"))
import ark_joint_wide as wide

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = np = None


@unittest.skipUnless(cv2 is not None, "Requires OpenCV with FFmpeg stream support and numpy")
class WideHudTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=os.getenv("ARK_EVIDENCE_OUTPUT"))
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).absolute()
        self.root = self.base/"训练"

    def video(self, *, size=(1920,872), count=8, mp4=False):
        path = self.base/("组合片段.mp4" if mp4 else "组合片段.avi")
        fourcc = cv2.VideoWriter_fourcc(*("mp4v" if mp4 else "MJPG"))
        writer = cv2.VideoWriter(str(path), cv2.CAP_FFMPEG, fourcc, 4, size)
        try:
            self.assertTrue(writer.isOpened())
            for i in range(count):
                img = np.zeros((size[1],size[0],3),np.uint8)
                img[0:160,0:160] = (10,160,50)
                img[4:70,855:1065] = (200,20+10*i,0)
                img[100:175,1710:1910] = (10,20,240)
                writer.write(img)
        finally:
            writer.release()
        return path

    def test_alignment_preserves_the_three_anchors(self):
        raw = np.random.default_rng(15).integers(0,256,(872,1920,3),dtype=np.uint8)
        strip = cv2.resize(raw,(1585,720),interpolation=cv2.INTER_AREA)
        expected = np.hstack([strip[:,:144],strip[:,296:1240],strip[:,1393:]])
        self.assertEqual(expected.shape,(720,1280,3))
        np.testing.assert_array_equal(wide._align(raw),expected)
        with self.assertRaises(ValueError):
            wide._align(raw[:-1])

    def test_real_decoder_and_manifest(self):
        from ark_joint_video import _manifest
        src = self.video()
        before = hashlib.sha256(src.read_bytes()).hexdigest()
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as spawn:
            info = wide.sample(self.root,src,"Wide01")
        cmd, opts = spawn.call_args
        self.assertEqual(spawn.call_count,1)
        self.assertNotIn(str(src)," ".join(cmd[0]))
        self.assertIn("protocol_whitelist;none",opts["env"]["OPENCV_FFMPEG_CAPTURE_OPTIONS"])
        self.assertTrue(opts["stdin"].closed)
        dest = self.root/"wide01"
        self.assertEqual(json.loads((dest/"done.json").read_bytes()),info)
        self.assertEqual(info["layout"],"wide-1920x872-v1")
        self.assertIs(info["hudOnly"],True)
        self.assertIs(info["canClick"],False)
        self.assertEqual(info["sourceSha"],before)
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(),before)
        self.assertEqual((info["samples"],info["lastMs"]),(2,1000))
        index = (dest/"index.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(index).hexdigest(),info["indexSha"])
        self.assertEqual(index.count(b"\r\n"),2)
        rows = [json.loads(s) for s in index.splitlines()]
        self.assertEqual(_manifest(self.root,"wide01",info),rows)
        self.assertEqual(info["hints"],sum(r["mint"] or r["border"] for r in rows))
        for i,r in enumerate(rows):
            self.assertEqual((r["seconds"],r["index"],r["ms"]),(i,4*i,i*1000))
            jpg = (dest/f"{i:05}.jpg").read_bytes()
            self.assertEqual(hashlib.sha256(jpg).hexdigest(),r["sha256"])
            im = cv2.imdecode(np.frombuffer(jpg,dtype=np.uint8),cv2.IMREAD_COLOR)
            self.assertEqual(im.shape,(720,1280,3))
            for y,x,color in [(54,50,(10,160,50)),(30,640,(200,20+40*i,0)),(110,1190,(10,20,240))]:
                np.testing.assert_allclose(im[y,x],color,atol=7)

    def test_hud_only_marker_is_checked_and_bad_image_writes_abort(self):
        from ark_joint_video import _manifest
        from ark_supply_video import read
        src = self.video(count=2)
        info = wide.sample(self.root,src,"hud")
        manifest = self.root/"hud"/"done.json"
        for change in ({"layout":"native"},{"hudOnly":False},{"canClick":True}):
            manifest.write_text(json.dumps(info | change), encoding="utf8")
            with self.subTest(change=change), self.assertRaises(ValueError):
                _manifest(self.root,"hud",info)
        def corrupt(path):
            data = read(path)
            return data[:-1] if path.suffix==".jpg" else data
        with patch("ark_supply_video.read",corrupt), self.assertRaises(ValueError):
            wide.sample(self.root,src,"damaged")
        self.assertEqual(list(self.root.iterdir()),[self.root/"hud"])

    def test_cli_and_existing_or_unfinished_batch_rejected(self):
        src = self.video(count=2)
        command = [sys.executable,"-B","-X","utf8",str(ROOT/"tools/ark_joint_wide.py"),"sample",
                   str(self.root),str(src),"demo"]
        report = subprocess.run(command,capture_output=True,check=True,timeout=30)
        self.assertIs(json.loads(report.stdout)["hudOnly"],True)
        (self.root/"partial").mkdir()
        (self.root/"partial"/"index.jsonl").write_bytes(b"unfinished")
        with patch.object(wide.decoder,"_source") as opened:
            for cid in ("demo","partial","../outside","con"):
                with self.subTest(cid=cid),self.assertRaises(ValueError):
                    wide.sample(self.root,src,cid)
            opened.assert_not_called()
        self.assertEqual((self.root/"partial"/"index.jsonl").read_bytes(),b"unfinished")
        self.assertEqual(json.loads((self.root/"demo"/"done.json").read_bytes()),json.loads(report.stdout))

    def test_rotation_metadata_rejected_by_real_decoder(self):
        src = self.video(count=2,mp4=True)
        # Change only our generated MP4's track matrix. The pixels stay 1920x872.
        data = bytearray(src.read_bytes())
        tkhd = data.index(b"tkhd")
        size = int.from_bytes(data[tkhd-4:tkhd],"big")
        matrix = tkhd-4+size-44
        self.assertEqual(struct.unpack_from(">9i",data,matrix),(65536,0,0,0,65536,0,0,0,1<<30))
        struct.pack_into(">9i",data,matrix,0,-65536,0,65536,0,0,0,0,1<<30)
        src.write_bytes(data)
        with self.assertRaisesRegex(ValueError,"1920×872"):
            wide.sample(self.root,src,"rotated")
        self.assertEqual(list(self.root.iterdir()),[])

    def test_reject_other_geometry_invalid_path_and_truncation(self):
        for size in [(1920,1080),(1920,870),(872,1920)]:
            with self.subTest(size=size), self.assertRaisesRegex(ValueError,"1920×872"):
                wide.sample(self.root,self.video(size=size,count=2),"wrong")
        src = self.video()
        raw = src.read_bytes()
        src.write_bytes(raw[:len(raw)//2])
        with self.assertRaises(ValueError):
            wide.sample(self.root,src,"cut")
        with patch.object(subprocess,"Popen") as spawn:
            for src in ("https://example.invalid/test.mp4","//server/x.avi","../x.mp4"):
                with self.subTest(src=src),self.assertRaises(ValueError):
                    wide.sample(self.root,src,"remote")
            spawn.assert_not_called()
        self.assertEqual(list(self.root.iterdir()),[])

    def test_partial_stream_bad_index_or_timestamp_never_publish(self):
        src = self.video(count=2)
        im = np.zeros((720,1280,3),np.uint8)
        def frames(bad):
            yield 0,0,im
            if bad is None:
                raise ValueError("partial")
            yield *bad,im
        for bad in (None,(1,999),(1,1100),(0,1000),(1,2000),(1,True)):
            with self.subTest(bad=bad),patch.object(wide,"_frames",return_value=frames(bad)):
                with self.assertRaises(ValueError):
                    wide.sample(self.root,src,"bad")
                self.assertEqual(list(self.root.iterdir()),[])

    def test_new_batch_appearing_during_sampling_is_preserved(self):
        src = self.video(count=2)
        other = self.root/"pending"
        def competing(*args):
            other.mkdir()
            (other/"data").write_bytes(b"do not replace")
            yield 0,0,np.zeros((720,1280,3),np.uint8)
        with patch.object(wide,"_frames",competing), self.assertRaises(ValueError):
            wide.sample(self.root,src,"pending")
        self.assertEqual((other/"data").read_bytes(),b"do not replace")
        self.assertEqual(list(self.root.iterdir()),[other])


if __name__ == "__main__":
    unittest.main()
