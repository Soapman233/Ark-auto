"""Offline capture checks. Neither suite can contact an ADB server."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_supply_capture as sample

WINDOW = b"  mCurrentFocus=Window{99aa u0 com.hypergryph.arknights/com.u8.sdk.U8UnityContext}\r\n"


class Clock:
    t = 0
    stopped = False

    def is_set(self):
        return self.stopped

    def wait(self, duration):
        self.t += duration

    def __call__(self):
        return self.t


def run(folder, source, clock=None, report=None):
    clock = clock or Clock()
    return sample.collect(folder, folder / "STOP-MUMU", source, clock, report or (lambda r: None), clock=clock)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stop = self.root / "STOP-MUMU"
        self.stop.write_bytes(b"untouched")
        self.calls = []
        valid = patch.object(sample, "validated_size", return_value=(1280,720))
        self.size = valid.start()
        self.addCleanup(valid.stop)

    def read(self, command):
        self.calls.append(command)
        return WINDOW if command == sample.FOCUS else b"offline only"

    def test_exact_window(self):
        self.assertEqual(sample.foreground(WINDOW), b"99aa")
        for other in (b"", b"mCurrentFocus=null", WINDOW*2, WINDOW.replace(b"u0",b"u1"),
                      WINDOW.replace(b"knights/",b"knights.something/"), b"topResumedActivity="+WINDOW):
            self.assertIsNone(sample.foreground(other))

    def test_parent_exit_does_not_retry_the_terminal_message(self):
        with patch.object(sample.sys,"stdout") as pipe, patch.object(sample.os,"write",side_effect=OSError) as write:
            pipe.fileno.return_value=77
            with self.assertRaises(InterruptedError):
                sample.emit(dict(finished=False))
            sample.emit(dict(finished=True))
            self.assertEqual(write.call_count,2)

    def test_no_launch_or_input_even_when_missing(self):
        with patch.object(sample, "find_adb", return_value=Path("dummy")), \
             patch.object(sample, "existing_adb", return_value=[]) as device, \
             patch.object(sample.subprocess,"run") as job:
            reader=sample.LocalReader()
            with self.assertRaises(ValueError):
                reader(("shell","input","tap","1","1"))
            with self.assertRaises(RuntimeError):
                reader(sample.FRAME)
            job.assert_not_called()
            device.return_value=[sample.SERIAL]
            job.return_value=subprocess.CompletedProcess([],0,b"abc")
            for cmd in (sample.FOCUS, sample.FRAME):
                self.assertEqual(reader(cmd),b"abc")
                self.assertEqual(job.call_args.args[0],["dummy","-s","127.0.0.1:16384",*cmd])

    def test_stop_marker_change_during_read_drops_unconfirmed_image(self):
        def switch(command):
            if command == sample.FRAME:
                self.stop.write_bytes(b"stop now")
            return self.read(command)
        result=run(self.root,switch)
        self.assertEqual(result["saved"],0)
        self.assertEqual(self.calls,[sample.FOCUS,sample.FRAME])
        self.assertEqual(self.stop.read_bytes(),b"stop now")

    def test_foreground_changes_in_capture(self):
        it=iter([WINDOW,b"never save",WINDOW.replace(b"99aa",b"aaaa")])
        result=run(self.root,lambda _:next(it))
        self.assertFalse(list(self.root.glob("*.png")))
        self.assertEqual(result["saved"],0)
        self.assertIn("前台",result["message"])

    def test_cancel_in_capture(self):
        clock=Clock()
        def cancel(cmd):
            if cmd == sample.FRAME:
                clock.stopped=True
            return self.read(cmd)
        self.assertEqual(run(self.root,cancel,clock)["saved"],0)
        self.assertFalse(list(self.root.glob("*.png")))

    def test_stalled_read_cannot_write_or_retry(self):
        clock=Clock()
        def stalled(cmd):
            if cmd == sample.FRAME:
                clock.t+=47
            return self.read(cmd)
        self.assertEqual(run(self.root,stalled,clock)["saved"],0)
        self.assertEqual(self.calls,[sample.FOCUS,sample.FRAME])

    def test_bounded_rate_and_unchanged_stop(self):
        result=run(self.root,self.read)
        self.assertEqual(result["saved"],1)
        self.assertEqual(result["reads"],90)
        self.assertFalse(result["verifiedLive"])
        self.assertEqual(self.calls,[sample.FOCUS,sample.FRAME,sample.FOCUS]*90)
        rows=[json.loads(line) for line in (self.root/"frames.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows),90)
        self.assertEqual(rows[-1]["startMs"],44500)
        self.assertEqual(self.stop.read_bytes(),b"untouched")

    def test_size_limit(self):
        with patch.object(sample,"MAX_BYTES",5):
            result=run(self.root,self.read)
        self.assertEqual(result["saved"],0)
        self.assertIn("容量",result["message"])

    def test_resolution_change_stops(self):
        self.size.side_effect=[(1280,720),(1920,1080)]
        result=run(self.root,self.read)
        self.assertEqual(result["saved"],1)
        self.assertIn("分辨率",result["message"])

    def test_refuses_overwrite(self):
        old=self.root/"frame-000.png"
        old.write_bytes(b"original")
        result=run(self.root,self.read)
        self.assertEqual(old.read_bytes(),b"original")
        self.assertEqual(result["saved"],0)


def replay():
    if not __debug__ or Path(sample.__file__).resolve().parent!=APP/"tools":
        raise RuntimeError("Unexpected replay root")
    kit=APP/".runtime/ark-full/ArkHarness/runtime/python.exe"
    report=dict(offline=True,deviceInputs=0,verifiedLive=False,rows=[])
    clock=Clock()
    trial=ROOT/".runtime/trial10"
    images=[(trial/f"joint034-{tag}.png").read_bytes() for tag in ("r3","pick")]
    def source(command):
        if command==sample.FOCUS:
            return WINDOW
        assert command==sample.FRAME
        return images[0 if clock.t<1 else 1]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        marker=root/"STOP-MUMU"
        marker.write_text("present")
        def progress(row):
            if row["reads"]==3:
                clock.stopped=True
        status=run(root,source,clock,progress)
        assert marker.read_text()=="present" and status["saved"]==2 and status["reads"]==3
        rows=[json.loads(s) for s in (root/"frames.jsonl").read_text().splitlines()]
        assert rows[0]["file"]==rows[1]["file"]!=rows[2]["file"]
        for i,(seconds,taken) in enumerate(((20,[]),(15,[0,3]))):
            row=rows[i*2]
            path=root/row["file"]
            assert path.read_bytes()==images[i] and row["sha256"]==sha256(images[i]).hexdigest()
            job=subprocess.run([str(kit),"-B","-X","utf8",str(APP/"tools/desktop_probe.py"),"--image",str(path)],
                               cwd=APP,capture_output=True,timeout=40,check=True)
            result=json.loads(job.stdout.splitlines()[-1])
            peer=result["supply"]
            assert result["source"]=="image" and result["ready"] is False and peer["canClick"] is False
            assert peer["seconds"]==seconds and [c["idx"] for c in peer["cards"] if c["soldOut"]]==taken
            report["rows"].append(dict(seconds=seconds,taken=taken,ready=False,sha256=row["sha256"]))
    out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT",ROOT/"runs/desktop/assessment063"))/"supply-samples"
    out.mkdir(parents=True,exist_ok=True)
    name="bundle" if ROOT!=APP else "source"
    (out/(name+".json")).write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print("PASS",name,"2 peer frames, zero inputs")


if __name__=="__main__":
    if sys.argv[1:]==["--replay"]:
        replay()
    else:
        unittest.main()
