"""Same-frame OCR regression tests. No live controller is initialized.

Run 'python tests/test_ladder_vision.py --offline' for the optional playback
benchmark using both installed portable ArkHarness runtimes and prior PNGs.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import ladder_vision


class FrameReuse(unittest.TestCase):
    def setUp(self):
        class Frame:
            def __init__(self, image):
                self.image = image
                self.context = object()
                self.results = {}
                self.calls = 0

            def node(self, name, **override):
                if not override and name in self.results:
                    return self.results[name]
                self.calls += 1
                if name == 'unavailable':
                    return None
                result = SimpleNamespace(name=name, best_result=None, hit=True,
                                         algorithm='Custom' if name == 'callback' else 'OCR')
                if name == 'Screen.Scene':
                    def leaf(key, text):
                        row = dict(box=[1, 1, 2, 2], text=text, score=.99)
                        return SimpleNamespace(name=key, algorithm='OCR', hit=True,
                                               raw_detail=dict(all=[row], filtered=[row], best=row))

                    def group(key, kind, *children):
                        return SimpleNamespace(name=key, algorithm=kind, hit=True,
                                               best_result=SimpleNamespace(sub_results=children))

                    choice = group('Or', 'Or', leaf('Prep.ReadyText', '准备就绪'))
                    hud = group('Screen.PrepHud', 'And', leaf('Rest.Text', '休息一下'), choice)
                    result = group('Screen.Scene', 'Or', hud)
                if not override:
                    self.results[name] = result
                return result

        def identify(frame, *a, **kw):
            frame.calls += 1
            return ('chess', '', 0.95)

        self.frame_type = Frame
        self.frame = Frame(np.zeros((4, 4, 3), np.uint8))
        self.native = SimpleNamespace(Frame=Frame)
        self.read = SimpleNamespace(card_identity=identify)
        module = SimpleNamespace(native=self.native, read=self.read)
        mask = patch.dict(sys.modules, {'harness.screen': module, 'harness': SimpleNamespace(screen=module)})
        mask.start()
        self.addCleanup(mask.stop)
        self.original = Frame.node
        self.hook = ladder_vision.install()
        self.addCleanup(self.hook.uninstall)

    def test_only_exact_request(self):
        frame = self.frame
        box = [0, 0, 2, 2]
        old = frame.node('Price', roi=box, expected=['1', '2'])
        self.assertIs(old, frame.node('Price', expected=['1', '2'], roi=list(box)))
        box[0] += 1
        self.assertIsNot(old, frame.node('Price', roi=box, expected=['1', '2']))
        box[0] -= 1
        self.assertIsNot(old, frame.node('Price', roi=box, expected=['2']))
        self.assertIsNot(old, frame.node('Price', roi=box, expected=['1', '2'], model='digits'))
        self.assertIsNot(old, frame.node('Name', roi=box, expected=['1', '2']))
        self.assertEqual(frame.calls, 5)

    def test_no_cross_frame_or_in_place_reuse(self):
        f = self.frame
        request = dict(roi=[0, 0, 3, 2])
        first = f.node('Price', **request)
        self.assertIsNot(self.frame_type(f.image).node('Price', **request), first)
        f.image[3, 3, 2] ^= 1  # A change outside the ROI also invalidates the frame.
        second = f.node('Price', **request)
        self.assertIsNot(first, second)
        f.image = f.image.copy()
        third = f.node('Price', **request)
        self.assertIsNot(third, second)
        f.context = object()
        self.assertIsNot(third, f.node('Price', **request))
        plain = f.node('Round.Number')
        f.image[1, 1, 0] = 255
        self.assertIsNot(plain, f.node('Round.Number'))
        self.assertEqual(self.hook.stats()['invalidations'], 4)

    def test_nested_hud_leaves_and_overrides(self):
        f = self.frame
        detail = f.node('Screen.Scene')
        hud = detail.best_result.sub_results[0].best_result.sub_results[0]
        self.assertIs(f.node('Rest.Text'), hud)
        self.assertIsNot(f.node('Rest.Text', roi=[0, 0, 3, 3]), hud)
        f.image[:] = 2
        self.assertIsNot(f.node('Rest.Text'), hud)
        self.assertEqual(self.hook.stats()['nestedHits'], 1)

    def test_upgrade_check_reuses_only_explicit_same_frame_ocr(self):
        old = self.hook.original
        leaf = SimpleNamespace(name='Shop.ConfirmLevelText', algorithm='OCR', hit=False)
        outer = SimpleNamespace(best_result=SimpleNamespace(sub_results=[leaf]))
        self.hook.original = lambda f, n, **kw: outer if n == 'Shop.DismissibleDetails' else old(f, n, **kw)
        self.frame.node('Shop.DismissibleDetails')
        self.assertIs(self.frame.node('Shop.ConfirmLevelText'), leaf)
        self.assertIsNot(self.frame.node('Shop.ConfirmLevelText', roi=[0, 0, 2, 2]), leaf)
        self.frame.image[0, 0, 1] = 2
        self.assertIsNot(self.frame.node('Shop.ConfirmLevelText'), leaf)

    def test_card_uses_both_rois_and_catalog(self):
        f = self.frame
        faces = {'one': ['first']}
        def card(name_x=0, face_y=1):
            return self.read.card_identity(f, [name_x, 0, 2, 1], 'expected',
                                           face_roi=[0, face_y, 1, 1], faces=faces)
        self.assertEqual(card(), card())
        card(name_x=1)
        card(face_y=2)
        faces['one'][0] = 'second'
        card()
        f.image[0, 1, 0] = 3
        card()
        self.assertEqual(f.calls, 5)
        self.assertEqual(self.hook.stats()['cardHits'], 1)

    def test_no_caching_missing_nodes_or_callbacks_and_restore(self):
        self.assertIs(ladder_vision.install(), self.hook)
        for name in ('unavailable', 'callback'):
            for _ in range(2):
                self.frame.node(name, roi=[1, 1, 1, 1])
        self.assertEqual(self.frame.calls, 4)
        self.hook.uninstall()
        self.assertIs(self.frame_type.node, self.original)


class ExactScene(unittest.TestCase):
    @staticmethod
    def detail(name, hit=False, children=()):
        return SimpleNamespace(name=name, hit=hit, best_result=SimpleNamespace(sub_results=children))

    def setUp(self):
        def node(kind, **params):
            return dict(recognition=dict(type=kind, param=params))
        self.cache = ladder_vision._SceneMisses()
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.resource = SimpleNamespace(hash='kit-alpha')
        self.context = SimpleNamespace(tasker=SimpleNamespace(resource=self.resource))
        self.names = ['Screen.EnemyPanel', 'Screen.CommandDetails', 'Screen.PrepHud', 'Battle.Active']
        self.ocr = node('OCR', roi=[1, 2, 5, 7], roi_offset=[0]*4, expected=['ok'], model='default')
        self.other = node('ColorMatch', roi=[10, 11, 12, 13], roi_offset=[0]*4)
        self.nodes = {
            'Screen.Scene':node('Or', any_of=self.names),
            'Screen.EnemyPanel':node('Or', any_of=['Icon', 'Header']),
            'Icon':self.other, 'Header':node('And', all_of=['Icon', self.ocr]),
            'Screen.CommandDetails':node('And', all_of=['Screen.PrepHud','Command.Panel']),
            'Command.Panel':node('And', all_of=['View']),
            'View':node('OCR', roi=[24,29,5,6], roi_offset=[0]*4),
        }
        self.hud = self.detail('Screen.PrepHud',True)
        self.panel = self.detail('Command.Panel',False,[self.detail('View')])
        self.command = self.detail('Screen.CommandDetails',False,[self.hud,self.panel])
        self.enemy = self.detail('Screen.EnemyPanel',False,[self.detail('Icon'), self.detail('Header')])
        self.whole = Mock(return_value=self.detail('Screen.Scene',True,[self.enemy,self.command,self.hud]))
        probe = patch.object(ladder_vision, '_direct_scene', return_value=self.detail('Or',True,[self.hud]))
        self.direct = probe.start()
        self.addCleanup(probe.stop)

    def read(self):
        frame = SimpleNamespace(image=self.image, context=self.context, data=self.nodes.__getitem__, results={})
        return self.cache.read(frame, self.whole)

    def test_exact_branch_omission_rechecks_hud_and_every_touched_crop(self):
        self.read()
        self.image[719,1279,2] = 1
        self.read()
        self.assertEqual(self.direct.call_args.args[-1],self.names[2:])
        self.image[8,5,0] = 1
        self.read()
        self.assertEqual(self.direct.call_args.args[-1],[self.names[0], *self.names[2:]])
        self.image[20,21,1] = 1
        self.read()
        self.assertEqual(self.direct.call_args.args[-1],[self.names[0], *self.names[2:]])
        self.resource.hash = 'kit-beta'
        self.read()
        self.assertEqual(self.whole.call_count,2)

    def test_dynamic_roi_and_catalog_mutation_fall_back(self):
        self.read()
        self.ocr['recognition']['param']['model'] = 'updated'
        self.nodes['View']['recognition']['param']['roi_offset'][2] = 3
        self.read()
        self.other['recognition']['param']['roi'] = 'dynamic'
        self.read()
        self.direct.assert_not_called()

    def test_command_must_have_been_tested_and_hud_must_be_visible(self):
        self.command.best_result.sub_results = []
        self.read()
        self.direct.return_value = self.detail('Or',True,[self.detail('Battle.Active',True)])
        self.read()
        self.assertEqual(self.direct.call_args.args[-1],self.names[1:])
        self.assertEqual(self.whole.call_count,2)
        self.assertEqual(self.cache.skips,0)

    def test_incomplete_or_does_not_prove_absence(self):
        self.enemy.best_result.sub_results.pop()
        self.read()
        self.read()
        self.assertEqual(self.direct.call_args.args[-1],[self.names[0], *self.names[2:]])

    def test_panel_first_still_checks_hud_and_rechecks_changed_panel_pixels(self):
        params = self.nodes['Screen.CommandDetails']['recognition']['param']
        params.update(all_of=['Command.Panel', 'Screen.PrepHud'], box_index=1)
        self.command.best_result.sub_results = [self.panel]
        self.read()
        self.read()
        self.assertEqual(self.direct.call_args.args[-1], self.names[2:])
        self.image[29,24,0] = 1
        self.read()
        self.assertEqual(self.direct.call_args.args[-1], self.names[1:])

    def test_panel_first_does_not_trust_unknown_box_or_incomplete_panel(self):
        params = self.nodes['Screen.CommandDetails']['recognition']['param']
        params.update(all_of=['Command.Panel', 'Screen.PrepHud'], box_index=0)
        self.command.best_result.sub_results = [self.panel]
        self.read()
        self.read()
        self.assertEqual(self.direct.call_args.args[-1], self.names[1:])
        params['box_index'] = 1
        self.panel.best_result.sub_results = []
        self.cache.misses.clear()
        self.read()
        self.read()
        self.assertEqual(self.direct.call_args.args[-1], self.names[1:])

    def test_cache_expires_and_only_explicit_misses_are_eligible(self):
        with patch.object(ladder_vision, 'monotonic',return_value=1):
            for _ in range(5):
                self.read()
            self.assertEqual(self.direct.call_count,3)
        with patch.object(ladder_vision, 'monotonic',return_value=10):
            self.read()
            self.assertEqual(self.whole.call_count,3)
        self.whole.return_value = self.detail('Screen.Scene',True,[self.detail('Battle.Active',True)])
        self.resource.hash = 'new'
        self.read()
        self.assertEqual(self.cache.misses,{})


def _probe():
    """Child process in a disposable working directory; no launch/worker imports."""
    kit = Path(sys.executable).resolve().parents[1]
    os.environ['PATH'] = str(kit/'runtime') + os.pathsep + os.environ['PATH']
    os.environ['ARK_HARNESS_CONFIG'] = 'config.yaml'
    from PIL import Image
    from maa.tasker import Tasker
    from maa.resource import Resource
    from maa.custom_recognition import CustomRecognition
    from harness.screen.native import OfflineController, Frame
    from harness.screen.session import run, task_recognition, SessionRecognizers
    from harness.screen.device.hud import load_slots
    from harness.screen import read

    Tasker.set_log_dir(Path.cwd())
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    controller = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
    if not (resource.use_cpu() and resource.post_bundle(kit/'resource').wait().succeeded
            and controller.set_screenshot_use_raw_size(True)
            and controller.post_connection().wait().succeeded):
        raise RuntimeError('offline recognition resource initialization failed')
    tasker = Tasker()
    if not tasker.bind(resource, controller):
        raise RuntimeError('could not bind the offline controller')
    tasker.screen_recognizers = SessionRecognizers(resource)
    reader = read.Reader(read.CATALOG, load_slots())
    reader.mode_id_hint = 'mode_single_15'
    reader.stage_hint = 'act3autochess_m11'
    timings = []

    class Counted:
        def __init__(self, context):
            self.context, self.n = context, 0

        def run_recognition(self, *args, **kwargs):
            self.n += 1
            return self.context.run_recognition(*args, **kwargs)

        def get_node_data(self, name):
            return self.context.get_node_data(name)

    def measure(ctx, image, previous, enabled):
        hook = ladder_vision.install() if enabled else None
        try:
            traced = Counted(ctx)
            frame = Frame(traced, image)
            recognition = read.ScreenRecognition(reader)
            t0 = perf_counter()
            if frame.scene() != 'preparation':
                raise AssertionError('expected preparation')
            mode = reader.read_mode(frame)
            update = recognition.read_shop_update(frame, previous, mode)
            t1, n1 = perf_counter(), traced.n
            # A reward causes the worker to retry a full read of this same
            # frame. For ordinary frames repeat the update as a separate probe.
            again = (reader.read(frame) if update is None else
                     recognition.read_shop_update(frame, previous, mode))
            t2 = perf_counter()
            return (update, again), dict(firstMs=round(1000*(t1-t0), 2), firstCalls=n1,
                                         repeatMs=round(1000*(t2-t1), 2), repeatCalls=traced.n-n1,
                                         cache=hook.stats() if hook else None)
        finally:
            if hook:
                hook.uninstall()

    class Compare(CustomRecognition):
        failure = None
        def analyze(self, context, argv):
            try:
                old = reader.read(Frame(context, argv.image))
                order = [True, False] if len(timings) % 2 else [False, True]
                pair = {flag: measure(context, argv.image, old, flag) for flag in order}
                before, after = pair[False], pair[True]
                if before[0] != after[0]:
                    raise AssertionError('recognized states differ')
                if after[1]['repeatCalls'] >= before[1]['repeatCalls']:
                    raise AssertionError('no repeated inference avoided')
                timings.append(dict(frame=number, fallback=before[0][0] is None,
                                    stock=before[1], cached=after[1]))
            except Exception as exc:
                self.failure = exc
            return (0, 0, 1, 1)

    probe = Compare()
    # Prevent the reader's optional training sample writer from touching the kit.
    with patch.object(read, 'save_board_sample', lambda *args: None), \
            task_recognition(tasker, 'ArkReadScreen', probe):
        for number in (1797766956833, 1797770551378, 1797770770548, 1797771508166):
            path = ROOT / '.runtime/court-mumu-01' / f'{number}.png'
            with Image.open(path) as picture:
                controller.image = np.asarray(picture.convert('RGB'))[:, :, ::-1].copy()
            result = run(tasker, 'ReadScreen')
            if probe.failure:
                raise probe.failure
            if not result.succeeded:
                raise RuntimeError('offline task failed')
    if len(timings) != 4 or not any(row['fallback'] for row in timings):
        raise AssertionError('incomplete coverage')
    print(json.dumps({'runtime': kit.parent.name, 'timings': timings}))


def offline():
    for name in ('ark-kit', 'ark-full'):
        exe = ROOT / '.runtime' / name / 'ArkHarness/runtime/python.exe'
        with tempfile.TemporaryDirectory(prefix='ladder-vision-') as temp:
            subprocess.run([str(exe), '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--probe'],
                           cwd=temp, check=True, timeout=150)


if __name__ == '__main__':
    if sys.argv[1:] == ['--offline']:
        offline()
    elif sys.argv[1:] == ['--probe']:
        _probe()
    else:
        unittest.main()
