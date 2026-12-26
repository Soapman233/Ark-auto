"""Regression playback for the local OCR fast path. Never imports an ADB client."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import cv2 as cv
import numpy as np

from tools import fast_vision as fast
from tools.field_vision import Vision, MAA


ARCHIVE = Path(__file__).resolve().parents[1] / '.runtime/court-mumu-01'


class FastCache(TestCase):
    def test_exact_crops_only(self):
        class Stub:
            regions = {'num': (0, 0, 4, 4)}
            calls = 0

            def read(self, image, box, threshold):
                self.calls += 1
                return str(self.calls)

        r = fast._Reader(Stub())
        im = np.zeros((8, 8, 3), np.uint8)
        self.assertEqual(r.read(im, 'num'), '1')
        im[7, 7] = 255
        self.assertEqual(r.read(im, (0, 0, 4, 4)), '1')
        self.assertEqual(r.read(im, 'num', .95), '2')
        self.assertEqual(r.read(im, (0, 0, 2, 8)), '3')
        im[3, 3, 2] = 1
        self.assertEqual(r.read(im, 'num'), '4')
        for n in range(600):
            im[0, 0] = (0, n//256, n%256)
            r.read(im, 'num')
        self.assertLessEqual(len(r.cache), 512)

    def test_empty_or_bad_frame(self):
        with patch.object(fast.live, '_texts', return_value=[]):
            self.assertEqual(fast.scan(None, np.zeros((720, 1280, 3), np.uint8))['scene'], 'unknown')
        with self.assertRaises(ValueError):
            fast.scan(None, np.zeros((640, 360, 3), np.uint8))


class FastPlayback(TestCase):
    def setUp(self):
        if not (MAA/'resource/PaddleOCR/rec/inference.onnx').exists():
            self.skipTest('local MAA resources unavailable')
        self.vision = Vision()

    def frame(self, n):
        path = ARCHIVE / f'{n}.png'
        if not path.is_file():
            self.skipTest('local N15 shop recordings unavailable')
        return cv.imread(str(path))

    def quick(self, n):
        with patch.object(fast.live, '_texts', side_effect=AssertionError('unexpected full detection')):
            return fast.scan(self.vision, self.frame(n))

    def test_repeat_buy_and_remove(self):
        initial = self.quick(1797766956833)
        before = self.vision._fast_ocr.misses
        self.assertEqual(initial, self.quick(1797766956833))
        self.assertEqual(before, self.vision._fast_ocr.misses)
        self.assertEqual([c['name'] for c in initial['cards']], ['随身身份牌','镜匠','折桠','杰克'])
        chosen = self.quick(1797766958612)
        self.assertEqual(chosen['operator'], '镜匠')
        self.assertEqual(chosen['confirm']['x'], 689)
        self.assertTrue(any(t['text'] == '确认购买' for t in chosen['texts']))
        purchased = self.quick(1797766960898)
        self.assertIsNone(purchased['confirm'])
        self.assertEqual(purchased['gold'], 2)
        self.assertEqual([c['x'] for c in purchased['cards']], [527,851,1013])
        self.assertEqual(self.quick(1797766970701)['operator'], '折桠')

    def test_upgrade_and_grayed_out_level(self):
        preview = self.quick(1797767466344)
        self.assertEqual((preview['shop'], preview['upgradePreview']), (1, 2))
        self.assertEqual(preview['confirm']['x'], 387)
        disabled = self.quick(1797767836729)
        self.assertEqual((disabled['gold'], disabled['shop'], disabled['upgrade']['cost']), (9, 3, 10))
        self.assertEqual(self.quick(1797768057235)['cards'][-1]['name'], '青枳')

    def test_inspect_facing_and_item(self):
        self.assertEqual(self.quick(1797766974834)['operator'], '折桠')
        card = self.quick(1797770516969)
        self.assertEqual((card['scene'], card['operator']), ('inspect', '卡达'))
        self.assertIn('出售', [t['text'] for t in card['texts']])
        drag = self.quick(1797766966800)
        self.assertEqual((drag['scene'], drag['operator']), ('facing', '镜匠'))
        self.assertEqual(drag['facing'], {'x':459, 'y':428})
        self.assertIn('点击取消', [t['text'] for t in drag['texts']])
        item = self.quick(1797771294365)
        self.assertEqual((item['scene'], item['item']), ('equipment', '奥术法阵'))

    def test_boss_and_hidden_counter(self):
        self.assertEqual(self.quick(1797771110159)['round'], 14)
        hidden = self.quick(1797771211419)
        self.assertTrue(hidden['hiddenCounter'])
        self.assertEqual((hidden['round'], hidden['hp'], hidden['shop']), (15, 12, 6))
        self.assertEqual(hidden['visibleBonds'], {'灵巧':282, '奇迹':146, '奥术':10})
        self.assertEqual(self.quick(1797770814900)['cards'][-1]['name'], '夕')

    def test_popup_never_reuses_previous_shop(self):
        self.quick(1797771110159)
        z = fast.scan(self.vision, self.frame(1797771112219))
        self.assertEqual(self.vision._fast_ocr.slow, 1)
        self.assertEqual((z['scene'], z['popup']), ('popup', '确认准备'))
        self.assertFalse(z['cards'])
        self.assertIsNone(z['ready'])

    def test_center_prompt_during_shop_transition(self):
        shop = self.frame(1797771110159)
        prompt = self.frame(1797771112219)
        shop[192:519] = prompt[192:519]
        z = fast.scan(self.vision, shop)
        self.assertEqual(self.vision._fast_ocr.slow, 1)
        self.assertEqual(z['scene'], 'popup')
        self.assertFalse(z['cards'])
