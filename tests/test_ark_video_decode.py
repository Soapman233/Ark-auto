"""Synthetic local video tests only. No saved recordings or capture devices."""
import io
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_video_decode as video

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = np = None


class Validation(unittest.TestCase):
    def test_invalid_options_before_open(self):
        with patch.object(video, "_source") as source:
            for options in (
                dict(fps=True), dict(fps=0), dict(fps=float("nan")), dict(fps=121),
                dict(start=-1), dict(end=0), dict(start=1, end=1), dict(start=10**1000),
                dict(start=float("nan")), dict(end=float("inf")), dict(end=14401),
                dict(max_frames=0), dict(max_frames=True), dict(max_frames=20001),
                dict(crop=(True,0,320,180)), dict(crop=(0,0,0,0)), dict(crop=(0,0,300,180)),
                dict(crop=(-2,0,320,180)), dict(crop=[0,0,320,180]), dict(crop=(1,2,3))):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    next(video.iter_frames("ignored.avi", **options))
            source.assert_not_called()

    def test_urls_devices_and_playlists_never_reach_decoder(self):
        with patch.object(video.subprocess, "Popen") as spawn:
            for path in ("", 0, None, b"sample.avi", "http://example.invalid/a.mp4", "file:demo.avi",
                         "pipe:0", "rtsp://example.invalid/c.avi", r"\\server\share\g.avi",
                         r"\\?\C:\x.avi", r"\\.\video.avi", "//share/x.mkv", "../bad.mp4",
                         "clip.m3u8", "clip.mpd", "clip.ts", "bad.avi:other.avi", "bad\x00.avi"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    next(video.iter_frames(path))
            spawn.assert_not_called()

    def test_bad_magic_and_truncated_container(self):
        with tempfile.TemporaryDirectory(dir=os.getenv("ARK_EVIDENCE_OUTPUT")) as tmp, \
             patch.object(video.subprocess, "Popen") as spawn:
            for ext in ("avi", "mp4", "mov", "mkv", "webm"):
                p = Path(tmp)/("clip."+ext)
                p.write_bytes(b"#EXTM3U\n" + b"segment.ts\n"*100)
                with self.subTest(ext=ext), self.assertRaises(ValueError):
                    next(video.iter_frames(p))
            p = Path(tmp)/"cut.avi"
            p.write_bytes(b"RIFF\xff\xff\xff\xffAVI LIST" + bytes(64))
            with self.assertRaises(ValueError):
                next(video.iter_frames(p))
            spawn.assert_not_called()

    def test_decoder_has_no_allowed_external_protocol(self):
        for fmt in set(video._FORMATS.values()):
            opts = dict(row.split(";") for row in video._options(fmt).split("|"))
            self.assertEqual(opts["protocol_whitelist"],"none")
            self.assertEqual(opts["input_format"],fmt)
            self.assertNotIn("hls",opts["format_whitelist"])
            if fmt == "mov":
                self.assertEqual((opts["enable_drefs"],opts["use_absolute_path"]),("0","0"))


@unittest.skipUnless(cv2 is not None, "Requires OpenCV with FFmpeg stream support and numpy")
class GeneratedVideo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.getenv("ARK_EVIDENCE_OUTPUT"))
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def make(self, *, width=320, height=180, ext="avi", codec="MJPG", rate=12):
        path = self.root/("本地合成 片段."+ext)
        writer = cv2.VideoWriter(str(path),cv2.CAP_FFMPEG,cv2.VideoWriter_fourcc(*codec),rate,(width,height))
        try:
            self.assertTrue(writer.isOpened())
            active = width*9//16
            y = (height-active)//2
            for i in range(24):
                image = np.full((height,width,3), (0,0,250),dtype=np.uint8)
                image[y:y+active] = (20+i*8,80,170)
                writer.write(image)
        finally:
            writer.release()
        return path

    def test_mjpg_timestamps_color_shape_and_owned_buffers(self):
        path = self.make()
        rows = list(video.iter_frames(path))
        self.assertEqual([(i,t) for i,t,_ in rows],[(0,0),(6,500),(12,1000),(18,1500)])
        for index,_,frame in rows:
            self.assertEqual(frame.shape,(720,1280,3))
            self.assertEqual(frame.dtype,np.uint8)
            self.assertTrue(frame.flags.c_contiguous and frame.flags.owndata)
            np.testing.assert_allclose(frame[360,640],(20+8*index,80,170),atol=6)
        self.assertFalse(np.shares_memory(rows[0][2],rows[-1][2]))

    def test_1080p_60fps_downsample(self):
        path = self.make(width=1920,height=1080,rate=60)
        rows = list(video.iter_frames(path,fps=10))
        self.assertEqual([(i,t) for i,t,_ in rows],[(0,0),(6,100),(12,200),(18,300)])
        for i,_,frame in rows:
            self.assertEqual(frame.shape,(720,1280,3))
            np.testing.assert_allclose(frame[360,640],(20+8*i,80,170),atol=6)

    def test_non_integer_stride_half_open_time_and_original_index(self):
        rows = [(i,t) for i,t,_ in video.iter_frames(self.make(),start=.2,end=1.2,fps=5)]
        self.assertEqual(rows,[(3,250),(5,417),(8,667),(10,833),(12,1000)])

    def test_above_source_fps_never_duplicates(self):
        rows = [(i,t) for i,t,_ in video.iter_frames(self.make(),fps=60,end=.25)]
        self.assertEqual(rows,[(0,0),(1,83),(2,167)])

    def test_crop_rejects_distortion_and_removes_overlay(self):
        path = self.make(height=240)
        for crop in (None, (0,62,320,180), (1,0,320,180)):
            with self.subTest(crop=crop), self.assertRaises(ValueError):
                next(video.iter_frames(path,crop=crop))
        rows = list(video.iter_frames(path,crop=(0,30,320,180),end=.1))
        self.assertEqual(len(rows),1)
        for y in (40,680):
            np.testing.assert_allclose(rows[0][2][y,640], (20,80,170),atol=6)

    def test_limits_and_empty_windows_do_not_report_success(self):
        path = self.make()
        for opts in (dict(start=2),dict(end=2.1),dict(start=1.99),dict(max_frames=1)):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                list(video.iter_frames(path,**opts))
        self.assertEqual(len(list(video.iter_frames(path,max_frames=1,end=.5))),1)

    def test_source_lock_and_early_close_release_handles(self):
        path = self.make()
        stream = video.iter_frames(path,fps=12)
        try:
            self.assertEqual(next(stream)[0],0)
            if os.name == "nt":
                with self.assertRaises(OSError):
                    path.rename(path.with_suffix(".old"))
            with patch.object(Path,"lstat",side_effect=FileNotFoundError()), self.assertRaises(ValueError):
                next(stream)
        finally:
            stream.close()
        stream = video.iter_frames(path)
        self.assertEqual(next(stream)[0],0)
        stream.close()
        path.unlink()
        self.assertFalse(path.exists())

    def test_hardlink_rejected_before_spawn(self):
        path = self.make()
        alias = self.root/"alias.avi"
        try:
            alias.hardlink_to(path)
        except OSError:
            self.skipTest("Hard links unavailable")
        with patch.object(video.subprocess, "Popen") as spawn:
            for p in (path,alias):
                with self.assertRaises(ValueError):
                    next(video.iter_frames(p))
            spawn.assert_not_called()

    def test_stalled_worker_is_cancelled_without_real_process(self):
        cancelled = Event()
        proc = Mock()
        proc.stdout.read.side_effect = lambda _: b"" if cancelled.wait(2) else b"timeout"
        with patch.object(video, "_MAX_ACTIVE", .1), self.assertRaises(ValueError):
            next(video._stream(proc, lambda:None, 1, cancelled.set))
        self.assertTrue(cancelled.is_set())
        proc.kill.assert_not_called()

    def test_only_read_handle_passed_and_parent_env_unchanged(self):
        path = self.make()
        real = video.subprocess.Popen
        with patch.dict(os.environ,{"OPENCV_FFMPEG_CAPTURE_OPTIONS":"input_format;hls"}), \
             patch.object(video.subprocess,"Popen",wraps=real) as spawn:
            self.assertEqual(len(list(video.iter_frames(path,end=.25))),1)
            self.assertEqual(os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"],"input_format;hls")
        args, kwargs = spawn.call_args
        self.assertEqual(args[0][0],sys.executable)
        self.assertNotIn(str(path)," ".join(args[0]))
        self.assertEqual(kwargs["stdin"].mode,"rb")
        self.assertTrue(kwargs["stdin"].closed)
        self.assertEqual(kwargs["env"]["OPENCV_FFMPEG_CAPTURE_OPTIONS"],video._options("avi"))

    def test_malformed_avi_rejected_in_isolation(self):
        path = self.root/"empty.avi"
        path.write_bytes(b"RIFF"+(248).to_bytes(4,"little")+b"AVI LIST"+bytes(240))
        with self.assertRaises(ValueError):
            list(video.iter_frames(path))

    def test_other_standard_containers(self):
        for ext, codec in (("mp4","mp4v"),("mkv","MJPG")):
            with self.subTest(ext=ext):
                rows = [(i,t) for i,t,_ in video.iter_frames(self.make(ext=ext,codec=codec))]
                self.assertEqual(rows,[(0,0),(6,500),(12,1000),(18,1500)])

    def test_incomplete_nonmonotonic_or_oversize_child_stream(self):
        packet = video._PACKET.pack
        first = packet(0,0) + bytes(1280*720*3)
        for trailing in (packet(1,500)+b"x", packet(0,500), packet(1,0), packet(video._MAX_SOURCE,1),
                         packet(1,video._MAX_SECONDS*1000+1), packet(video._END,2), b""):
            proc = Mock(stdout=io.BytesIO(first+trailing))
            with self.subTest(part=trailing[:8]), self.assertRaises(ValueError):
                list(video._stream(proc, lambda:None, 2))


if __name__ == "__main__":
    unittest.main()
