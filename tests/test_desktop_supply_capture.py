"""Offline capture checks. No test can contact an ADB server."""
from contextlib import ExitStack
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_supply_capture as sample
import desktop_control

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

    def test_late_commit_failure_keeps_reviewable_prefix(self):
        import desktop_supply_review as review
        from unittest.mock import Mock
        for failure in ("short-row","rename","short-image","repeat"):
            with self.subTest(failure=failure):
                folder=self.root/failure
                folder.mkdir()
                folder=folder/("a"*32)
                folder.mkdir()
                real_open=Path.open
                frames=iter([b"first",b"first" if failure=="repeat" else b"second"])
                progress=[]

                def short_write(path,*args,**kw):
                    stream=real_open(path,*args,**kw)
                    if (args and args[0]=="xb" and
                        (failure=="short-image" and path.name=="frame-001.part" or
                         failure in ("short-row","repeat") and path.name=="frames.jsonl")):
                        wrapper=Mock(wraps=stream)
                        wrapper.__enter__=Mock(return_value=wrapper)
                        wrapper.__exit__=Mock(side_effect=stream.__exit__)
                        wrapper.write.side_effect=lambda b:stream.write(b[:3] if progress else b)
                        return wrapper
                    return stream

                rename=Path.rename
                def fail_second(path,target):
                    if failure=="rename" and progress:
                        raise OSError("locked")
                    return rename(path,target)

                with patch.object(Path,"open",short_write),patch.object(Path,"rename",fail_second):
                    result=run(folder,lambda cmd:WINDOW if cmd==sample.FOCUS else next(frames),
                               report=progress.append)
                self.assertEqual([p["saved"] for p in progress],[1])
                self.assertEqual((result["reads"],result["recorded"],result["saved"],result["bytes"]),(2,1,1,5))
                self.assertEqual(result["message"],"采样读写失败，已停止。")
                _,info,rows=review.manifest(folder.name,folder=folder)
                self.assertTrue(info["partial"])
                self.assertEqual([p["sha256"] for p in rows],[sha256(b"first").hexdigest()])
                self.assertFalse(list(folder.glob("*.part")))

    def test_never_remove_preexisting_staging_file(self):
        pending=self.root/"frame-000.part"
        pending.write_bytes(b"other")
        result=run(self.root,self.read)
        self.assertEqual(pending.read_bytes(),b"other")
        self.assertEqual((result["saved"],result["recorded"]),(0,0))


if find_spec("PIL") is not None:
    class CapturePixels(unittest.TestCase):
        """Exercise the actual PNG decoder in the bundled Python, without a device."""
        @staticmethod
        def png(mode, color, **options):
            import io
            from PIL import Image
            out=io.BytesIO()
            Image.new(mode,(640,360),color).save(out,format="PNG",**options)
            return out.getvalue()

        def test_damaged_final_read_preserves_reviewable_prefix(self):
            import zlib
            import desktop_supply_review as review
            good=self.png("RGB",(1,2,3))
            damaged=bytearray(good)
            start=damaged.index(b"IDAT")
            end=start+4+int.from_bytes(damaged[start-4:start],"big")
            damaged[start+4]^=123
            crc=bytes(damaged)
            damaged[end:end+4]=zlib.crc32(damaged[start:end]).to_bytes(4,"big")
            for kind,bad in (("crc",crc),("pixel stream",bytes(damaged)),
                             ("palette",self.png("P",1)),("alpha",self.png("RGBA",(1,2,3,254))),
                             ("tRNS",self.png("RGB",(4,5,6),transparency=(4,5,6)))):
                with self.subTest(kind=kind),tempfile.TemporaryDirectory() as tmp, \
                        patch.object(review,"ROOT",Path(tmp)):
                    sid="ab"*16
                    folder=Path(tmp)/"runs/desktop/supply-samples"/sid
                    folder.mkdir(parents=True)
                    queue=iter((good,bad))
                    clock=Clock()
                    def source(command):
                        if command==sample.FOCUS:
                            return WINDOW
                        self.assertEqual(command,sample.FRAME)
                        return next(queue)
                    result=sample.collect(folder,folder/"missing",source,clock,lambda _:None,clock=clock,
                                          guard=lambda:None,handoff_session="20250101-010101-abcdef")
                    self.assertEqual((result["reads"],result["recorded"],result["saved"]),(2,1,1))
                    self.assertFalse((folder/"frame-001.png").exists())
                    _,info,rows=review.manifest(sid)
                    self.assertTrue(info["partial"])
                    self.assertEqual(rows[0]["sha256"],sha256(good).hexdigest())
                    preview=review.preview(sid,rows[0]["file"],rows[0]["sha256"])
                    self.assertEqual(preview["manifestSha"],info["manifestSha"])

        def test_opaque_rgb_and_rgba(self):
            for data in (self.png("RGB",(1,2,3)),self.png("RGBA",(1,2,3,255))):
                self.assertEqual(sample.validated_size(data),(640,360))


class HandoffTests(unittest.TestCase):
    session = "20261220-121212-a0b1c2"
    identifier = "ab" * 16

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.runs = self.root / "runs/desktop"
        self.task = self.runs / self.session
        self.task.mkdir(parents=True)
        self.marker = self.root / ".runtime/STOP-MUMU"
        self.marker.parent.mkdir()
        self.folder = self.runs / "supply-samples" / self.identifier
        self.commands, self.events = [], []
        self.clock = Clock()
        # Never touch the installed task locks, real stdin, user profile or ADB.
        bind = self.stack.enter_context
        bind(patch.object(sample, "ROOT", self.root))
        self.claim = bind(patch.object(desktop_control, "claim"))
        self.reader = bind(patch.object(sample, "LocalReader", return_value=self.read))
        self.size = bind(patch.object(sample, "validated_size", return_value=(1280,720)))
        self.emit = bind(patch.object(sample, "emit", side_effect=self.events.append))

    def read(self, command):
        self.commands.append(command)
        if command == sample.FOCUS:
            return WINDOW
        self.assertEqual(command, sample.FRAME)
        return b"offline-frame"

    def guard(self):
        return sample.handoff_check(self.marker, self.runs, self.session)

    def start(self, confirm, *, auto=True):
        args = ["desktop_supply_capture.py", self.identifier]
        if auto:
            args.extend(["--handoff", self.session])
        with patch.object(sample.sys, "argv", args), patch.object(sample, "confirmation", side_effect=confirm):
            sample.main()

    def test_confirmation_rejects_missing_wrong_and_late_consent(self):
        for value in (b"", b"0", b"yes"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sample.confirmation(lambda: value)
        released = Event()
        def blocked():
            released.wait(2)
            return b""
        try:
            with self.assertRaises(ValueError):
                sample.confirmation(blocked, timeout=0)
        finally:
            released.set()

    def test_eof_after_confirmation_drops_frame_in_flight(self):
        pipe = Queue()
        pipe.put(b"1")
        self.addCleanup(pipe.put, b"")
        cancelled = sample.confirmation(pipe.get)
        self.assertFalse(cancelled.is_set())
        def close_window(command):
            if command == sample.FRAME:
                pipe.put(b"")
                self.assertTrue(cancelled.wait(2))
            return self.read(command)
        result = sample.collect(self.root, self.marker, close_window, cancelled,
                                self.events.append, clock=self.clock, guard=self.guard())
        self.assertEqual((result["reads"], result["saved"], result["recorded"]), (1,0,0))
        self.assertFalse(list(self.root.glob("*.png")))

    def test_permit_only_after_claim_and_before_source(self):
        self.marker.write_bytes(b"restored")
        def approve(_):
            self.claim.assert_called_once()
            self.reader.assert_not_called()
            self.assertFalse(self.folder.exists())
            self.assertEqual(self.events, [dict(awaitingPermit=True, session=self.session, sample=self.identifier)])
            return self.clock
        with patch.object(sample, "INTERVAL", 45):
            self.start(approve)
        self.assertEqual(self.commands, [sample.FOCUS, sample.FRAME, sample.FOCUS])
        self.assertEqual(self.events[-1]["saved"], 1)
        self.assertEqual(self.marker.read_bytes(), b"restored")

    def test_busy_lock_never_requests_permission(self):
        self.claim.side_effect = RuntimeError("busy")
        with self.assertRaisesRegex(RuntimeError, "busy"):
            self.start(lambda _: self.fail("unexpected permit"))
        self.assertEqual(self.events, [])
        self.reader.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_missing_permit_or_new_marker_during_handshake(self):
        def decline(_):
            raise ValueError("declined")
        with self.assertRaisesRegex(ValueError, "declined"):
            self.start(decline)
        def changed(_):
            self.marker.write_bytes(b"new stop")
            return self.clock
        with self.assertRaises(InterruptedError):
            self.start(changed)
        self.reader.assert_not_called()
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.marker.read_bytes(), b"new stop")

    def test_invalid_session_missing_or_replaced_directory(self):
        for invalid in ("", "../" + self.session, self.session[:-1], "20261220-121212-aaaaaa"):
            with self.subTest(session=invalid), self.assertRaises(ValueError):
                sample.handoff_check(self.marker, self.runs, invalid)
        verify = self.guard()
        self.task.rename(self.runs / "old")
        self.task.mkdir()
        with self.assertRaises(InterruptedError):
            verify()

    def test_task_blockers_before_and_after_permit(self):
        for name in ("STOP", "prior-stop", "prior-stop.superseded"):
            with self.subTest(name=name):
                verify = self.guard()
                path = self.task / name
                path.touch()
                with self.assertRaises(InterruptedError):
                    self.guard()
                with self.assertRaises(InterruptedError):
                    verify()
                path.unlink()

    def test_marker_replaced_with_same_bytes_and_time_or_removed(self):
        self.marker.write_bytes(b"")
        before = self.marker.stat()
        verify = self.guard()
        new = self.marker.with_name("replacement")
        new.touch()
        os.utime(new, ns=(before.st_atime_ns, before.st_mtime_ns))
        new.replace(self.marker)
        with self.assertRaises(InterruptedError):
            verify()
        verify = self.guard()
        self.marker.unlink()
        with self.assertRaises(InterruptedError):
            verify()

    def test_same_file_same_length_changed_bytes_with_preserved_mtime(self):
        self.marker.write_bytes(b"old!")
        before = self.marker.stat()
        verify = self.guard()
        self.marker.write_bytes(b"new!")
        os.utime(self.marker, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = self.marker.stat()
        self.assertTrue(os.path.samestat(before, after))
        self.assertEqual((before.st_size, before.st_mtime_ns), (after.st_size, after.st_mtime_ns))
        with self.assertRaises(InterruptedError):
            verify()

    def test_non_file_and_over_limit_markers_never_reach_handshake(self):
        self.marker.mkdir()
        with self.assertRaises(InterruptedError):
            self.start(lambda _: self.fail("unexpected permit"))
        self.marker.rmdir()
        self.marker.write_bytes(b"x" * 65536)
        self.guard()()
        self.marker.write_bytes(b"x" * 65537)
        with self.assertRaises(InterruptedError):
            self.start(lambda _: self.fail("unexpected permit"))
        self.assertEqual(self.events, [])
        self.reader.assert_not_called()

    def test_shared_marker_rejected_before_opening_source(self):
        self.marker.write_bytes(b"old")
        try:
            os.link(self.marker, self.root / "alias")
        except OSError as exc:
            self.skipTest(f"No hardlink support in temporary directory: {exc.errno}")
        with self.assertRaises(InterruptedError):
            self.start(lambda _: self.fail("unexpected permit"))
        self.assertEqual(self.events, [])
        self.reader.assert_not_called()

    def test_task_stop_at_frame_validation_prevents_save(self):
        def stop(_):
            (self.task / "STOP").touch()
            return (1280,720)
        self.size.side_effect = stop
        self.start(lambda _: self.clock)
        self.assertEqual(self.commands, [sample.FOCUS, sample.FRAME, sample.FOCUS])
        self.assertEqual(self.events[-1]["saved"], 0)
        self.assertFalse(list(self.folder.glob("*.png")))
        self.assertEqual((self.folder / "frames.jsonl").read_bytes(), b"")

    def assert_interrupted_duplicate(self, interrupt):
        def validate(_):
            if self.size.call_count == 2:
                interrupt()
            return (1280,720)
        self.size.side_effect = validate
        self.start(lambda _: self.clock)
        self.assertEqual(self.commands, [sample.FOCUS, sample.FRAME, sample.FOCUS] * 2)
        summary = json.loads((self.folder / "sample.json").read_text(encoding="utf8"))
        self.assertEqual(summary, self.events[-1])
        self.assertEqual((summary["reads"], summary["recorded"], summary["saved"]), (2,1,1))
        rows = (self.folder / "frames.jsonl").read_text(encoding="utf8").splitlines()
        self.assertEqual([json.loads(line)["index"] for line in rows], [1])
        self.assertEqual([p.name for p in self.folder.glob("*.png")], ["frame-000.png"])
        self.assertEqual((self.folder / "frame-000.png").read_bytes(), b"offline-frame")

    def test_task_stop_during_duplicate_validation_skips_second_record(self):
        self.assert_interrupted_duplicate((self.task / "STOP").touch)

    def test_cancel_during_duplicate_validation_skips_second_record(self):
        def cancel():
            self.clock.stopped = True
        self.assert_interrupted_duplicate(cancel)

    def test_manual_mode_no_handoff_and_preserves_old_marker(self):
        self.marker.write_bytes(b"manual")
        (self.task / "STOP").touch()
        with patch.object(sample, "INTERVAL", 45), patch.object(sample, "handoff_check") as handoff:
            self.start(lambda _: self.clock, auto=False)
            handoff.assert_not_called()
        self.assertFalse(any("awaitingPermit" in row for row in self.events))
        self.assertEqual(self.events[-1]["saved"], 1)
        self.assertEqual(self.marker.read_bytes(), b"manual")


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
