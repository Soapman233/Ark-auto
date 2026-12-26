"""MuMu adapter tests. All device, renderer, ADB and filesystem output is mocked."""
from io import BytesIO
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest.mock import MagicMock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import fast_mumu as fm


TOP = b'topResumedActivity=ActivityRecord{abc u0 com.hypergryph.arknights/.Main}'


def image(value=180):
    im = np.zeros((720, 1280, 3), np.uint8)
    im[:, :640, 1] = value
    return im


class FastCaptureTest(unittest.TestCase):
    def setUp(self):
        def fake(target, name, **args):
            p = patch.object(target, name, **args)
            self.addCleanup(p.stop)
            return p.start()

        fake(fm.io, 'connect')
        fake(fm.io, 'OUT')
        fake(fm.io, 'ROOT')
        self.stop = fake(fm.io, 'STOP').exists
        self.stop.return_value = False
        self.s = fake(fm, '_shell', return_value=TOP)
        self.adb = fake(fm.field, 'adb')
        self.foreground = fake(fm.field, 'foreground')
        self.ipc = fake(fm, '_Renderer').return_value
        self.ipc.size = fm.SIZE
        self.adb.return_value = struct.pack('<3I',1920,1080,1)
        self.ipc.read.return_value = image()
        self.d = fm.FastDevice()
        self.d._direct = True
        self.d.log = MagicMock()
        self.addCleanup(self.d.close)

    def test_ipc_two_checks_no_save(self):
        self.s.reset_mock()
        self.assertEqual(self.d.read(False).shape, (720, 1280, 3))
        self.assertEqual(self.s.call_args_list, [call(fm._FOREGROUND)]*2)
        self.assertEqual(self.d.size, (1920, 1080))
        self.assertEqual(self.d.backend, 'mumu-ipc')
        self.adb.assert_not_called()
        fm.io.OUT.__truediv__.assert_not_called()

    def test_frame_crop_color_and_orientation(self):
        raw = np.zeros((1080, 1920, 4), np.uint8)
        raw[0:250, :, 0] = 200
        raw[750:, :, 2] = 90
        adb = fm._raw_frame(struct.pack('<4I', 1920, 1080, 1, 1) + raw.tobytes())
        ipc = fm._bgr(raw[::-1], flip=True)
        self.assertTrue(np.array_equal(ipc, adb))
        self.assertListEqual(adb[10, 20].tolist(), [0, 0, 200])
        self.assertListEqual(adb[-10, 20].tolist(), [90, 0, 0])
        with self.assertRaises(ValueError):
            fm._raw_frame(struct.pack('<3I', 1080, 1920, 1) + raw.tobytes())

    def test_black_falls_back_to_png(self):
        self.ipc.read.return_value = image(0)
        frame = np.zeros((1080, 1920, 3), np.uint8)
        frame[:540] = 255
        self.adb.side_effect = [b'invalid raw', fm.cv.imencode('.png', frame)[1].tobytes()]
        self.assertEqual(self.d.read(False)[0, 0, 0], 255)
        self.assertEqual(self.d.backend, 'adb-png')
        self.ipc.close.assert_called_once()

    def test_all_sources_black(self):
        self.ipc.read.side_effect = OSError()
        self.adb.return_value = b'invalid'
        with patch.object(fm.field, 'normalized', return_value=(image(0), 1920, 1080)):
            with self.assertRaises(fm.Paused):
                self.d.read(False)
        self.assertFalse(self.d._stamp)

    def test_stale_frame_switch_to_adb(self):
        self.d.read(False)
        self.d._changed_at -= 2
        with patch.object(fm, '_raw_frame', return_value=image(80)):
            self.assertEqual(self.d.read(False)[0, 0, 1], 80)
        self.assertEqual(self.d.backend, 'adb-raw')
        self.ipc.close.assert_called_once()

    def test_small_change_after_gesture_is_not_lost(self):
        self.d.read(False)
        self.d._pending = True
        fresh = image()
        fresh[520:530, 450:460] = 255
        with patch.object(fm, '_raw_frame', return_value=fresh):
            frame = self.d.read(False)
        self.assertEqual(self.d.backend, 'adb-raw')
        self.assertEqual(frame[526, 456, 0], 255)

    def test_ambiguous_app_never_falls_back(self):
        self.s.side_effect = [TOP, TOP+b'\n'+TOP]
        with self.assertRaises(fm.Paused):
            self.d.read(False)
        self.adb.assert_not_called()
        self.foreground.assert_not_called()

    def test_guard_and_invalid_coordinates(self):
        self.d.read(False)
        for g in ([45, 60], [500, 500, 10, 20, 300], [1280, 456], [0, 200]):
            with self.assertRaises(fm.Paused):
                self.d.act(g)
        self.d._stamp = time.monotonic()-5.0
        with self.assertRaises(fm.Paused):
            self.d.act([610, 460])
        self.stop.return_value = True
        with self.assertRaises(fm.Paused):
            self.d.read(False)
        self.d.log.assert_not_called()

    def test_no_replay_when_gesture_result_unknown(self):
        self.d.read(False)
        self.s.reset_mock()
        self.s.side_effect = [TOP, OSError('socket closed'), TOP]
        for _ in range(2):
            with self.assertRaises(fm.Paused):
                self.d.act([610, 460], 0)
        self.assertEqual(self.s.call_args_list, [
            call(fm._FOREGROUND), call('input tap 915 690'), call(fm._FOREGROUND)])
        self.adb.assert_not_called()

    def test_swipe_and_evidence(self):
        self.d.read(False)
        self.ipc.read.return_value = image(90)
        after = self.d.act([500, 600, 840, 230, 300], 0, 'test')
        self.s.assert_any_call('input swipe 750 900 1260 345 300')
        self.assertEqual(after[0, 0, 1], 90)
        self.assertIn('inputMs', self.d.log.call_args.kwargs)
        fm.io.OUT.__truediv__.return_value.write_bytes.assert_called_once()

    def test_native_720p_and_no_rescale_for_gestures(self):
        self.ipc.size = fm.VIEW
        self.d.read(False)
        self.ipc.read.return_value = image(70)
        self.d.act([500,600,840,230,300], 0)
        self.s.assert_any_call('input swipe 500 600 840 230 300')

    def test_raw_720_and_reject_mid_session_size_change(self):
        self.ipc.read.side_effect = OSError()
        raw = np.zeros((720,1280,4), np.uint8)
        raw[:,:640,1] = 100
        self.adb.return_value = struct.pack('<4I',1280,720,1,0) + raw.tobytes()
        self.assertTrue(np.array_equal(self.d.read(False),image(100)))
        self.assertEqual(self.d.size,fm.VIEW)
        with self.assertRaises(fm.Paused):
            self.d._bind_size(fm.SIZE)
        with self.assertRaises(fm.Paused):
            self.d.act([500,600])

    def test_close_once(self):
        self.d.close()
        self.d.close()
        with self.assertRaises(fm.Paused):
            self.d.read(False)
        self.ipc.close.assert_called_once()


class SocketTest(unittest.TestCase):
    def request(self, payload):
        with patch.object(fm.ladder_adb.socket, 'create_connection') as conn:
            sock = conn.return_value.__enter__.return_value
            sock.makefile.return_value = BytesIO(payload)
            return fm._shell(fm._FOREGROUND)

    def test_shell_v2(self):
        frame = b'OKAYOKAY'+struct.pack('<BI', 1, len(TOP))+TOP
        self.assertEqual(self.request(frame+struct.pack('<BIB', 3, 1, 0)), TOP)
        for err in (b'FAIL', b'OKAYFAIL', frame, frame+struct.pack('<BIB', 3, 1, 1)):
            with self.assertRaises(OSError):
                self.request(err)
