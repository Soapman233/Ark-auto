"""Offline live OCR regressions. These tests do not import or connect to ADB."""
import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from field_vision import Vision, normalized
import live_vision


class LiveVision(TestCase):
    def test_no_guessing_empty_screen(self):
        with patch.object(live_vision, '_texts', return_value=[]):
            blank = live_vision.scan(None, np.zeros((720, 1280, 3), np.uint8))
        self.assertEqual(blank['scene'], 'unknown')
        self.assertEqual(blank['cards'], [])
        for key in ('hp', 'gold', 'round', 'slots', 'upgrade', 'confirm'):
            self.assertIsNone(blank[key])
        with self.assertRaises(ValueError):
            live_vision.scan(None, np.zeros((1080, 1920, 3), np.uint8))

    def test_shifted_card_centers_and_zero_agreement(self):
        centers = [203, 365, 689, 851, 1013]
        lines = [dict(x=1208, y=115, text='准备就绪'), dict(x=1191, y=673, text='收起'),
                 dict(x=63, y=659, text='升级')]
        values = {'ShopRoundOcr': '10', 'ShopGoldOcr': '。', 'ShopGoldWideOcr': '',
                  (52, 522, 23, 21): '6', (42, 580, 40, 47): 'III'}
        for x in centers:
            values[(x-50, 669, 113, 30)] = '杰克'
            values[(x-11, 522, 23, 21)] = '②'

        class Reader:
            def read(self, image, roi, threshold):
                return values.get(roi, '')

        frame = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(live_vision, '_texts', return_value=lines), \
                patch.object(live_vision, '_badges', return_value=[63]+centers):
            self.assertIsNone(live_vision.scan(Reader(), frame)['gold'])
            values['ShopGoldWideOcr'] = 'O'
            sample = live_vision.scan(Reader(), frame)
        self.assertEqual([c['x'] for c in sample['cards']], centers)
        self.assertTrue(all(c['cost']==2 for c in sample['cards']))
        self.assertEqual(sample['upgrade'], {'x':63, 'y':660, 'cost':6})
        self.assertEqual((sample['shop'],sample['round'],sample['gold']), (3,10,0))

    def test_offline_opening_and_deployment(self):
        folder = ROOT / '.runtime/live-steps'
        ids = [1797743610407, 1797743612003, 1797743708662, 1797743910189, 1797743936069, 1797743966904]
        files = [folder / f'{n}.png' for n in ids]
        if not all(f.exists() for f in files):
            self.skipTest('local deployment samples unavailable')
        v = Vision()
        result = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        json.dumps(result)
        shop, selected, facing, empty, battle, next_shop = result
        self.assertEqual([s['scene'] for s in result], ['shop','shop','facing','shop','battle','shop'])
        self.assertEqual([(c['name'],c['cost']) for c in shop['cards']],
                         [('随身身份牌',1),('杰克',2),('慕斯',2),('艾丝黛尔',2)])
        self.assertEqual(selected['confirm']['x'], 1013)
        self.assertEqual(len(selected['cards']), 3)
        self.assertEqual(facing['operator'], '艾丝黛尔')
        self.assertLessEqual(abs(facing['facing']['x']-640), 3)
        self.assertEqual(empty['gold'], 0)
        self.assertEqual(empty['cards'][0]['cost'], 1)
        self.assertEqual(battle['round'], 1)
        self.assertEqual([next_shop[k] for k in ('round','hp','gold','slots','shop')], [2,24,5,6,1])
        self.assertEqual(next_shop['upgrade']['cost'], 4)

    def test_offline_bounty_and_shop_upgrade(self):
        folder = ROOT / '.runtime/live-steps'
        files = [folder / f'{n}.png' for n in (1797744412047, 1797744436561, 1797744517532, 1797744519809)]
        if not all(f.exists() for f in files):
            self.skipTest('local upgrade samples unavailable')
        v = Vision()
        bounty, selected, preview, grown = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        self.assertEqual(bounty['scene'], 'bounty')
        self.assertEqual(len(bounty['bounties']), 3)
        self.assertIsNone(bounty['confirm'])
        self.assertLess(abs(selected['confirm']['x']-1016), 5)
        self.assertLess(abs(preview['confirm']['x']-387), 5)
        self.assertEqual((grown['gold'], grown['shop'], grown['slots']), (1, 2, 3))
        self.assertEqual(grown['upgrade'], {'x':225, 'y':660, 'cost':8})
        self.assertEqual([(c['name'], c['x']) for c in grown['cards']],
                         [('源石溶剂',527), ('幽灵鲨',689), ('幽灵鲨',1013)])

    def test_full_board_and_multiple_digit_gold(self):
        path = ROOT / '.runtime/live-steps/1797744982429.png'
        if not path.exists():
            self.skipTest('local full-board sample unavailable')
        scene = live_vision.scan(Vision(), normalized(path.read_bytes())[0])
        self.assertEqual([scene[k] for k in ('round','hp','gold','slots','shop')], [5,20,11,0,2])
        self.assertEqual(len(scene['cards']), 5)

    def test_final_price_column_and_upgrade_preview(self):
        folder = ROOT / '.runtime/live-steps'
        files = [folder / f'{n}.png' for n in (1797745364339, 1797745485216)]
        if not all(f.exists() for f in files):
            self.skipTest('six-column shop samples unavailable')
        v = Vision()
        preview, grown = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        self.assertEqual((preview['shop'],preview['upgradePreview'],preview['upgrade']['cost']), (3,4,10))
        self.assertEqual((grown['shop'],grown['upgrade']['cost']), (4,11))
        self.assertEqual([c['x'] for c in grown['cards']], [203,365,527,689,851,1013])

    def test_popup_and_return_to_battle(self):
        folder = ROOT / '.runtime/live-steps'
        files = [folder / f'{n}.png' for n in (1797746252337, 1797746254314, 1797746269905)]
        if not all(f.exists() for f in files):
            self.skipTest('local confirmation samples unavailable')
        v = Vision()
        popup, transition, battle = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        self.assertEqual((popup['scene'], popup['popup']), ('popup','确认准备'))
        self.assertGreater(popup['confirm']['x'], 850)
        self.assertFalse(popup['cards'])
        self.assertIsNone(transition['ready'])
        self.assertFalse(transition['cards'])
        self.assertEqual((battle['scene'],battle['round'],battle['hp']), ('battle',7,20))

    def test_round_eight_empty_slots(self):
        folder = ROOT / '.runtime/live-steps'
        files = [folder / f'{n}.png' for n in (1797746310768, 1797746430818, 1797746432990)]
        if not all(f.exists() for f in files):
            self.skipTest('round eight samples unavailable')
        v = Vision()
        before, facing, after = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        self.assertEqual((before['slots'], after['slots']), (0, 0))
        self.assertEqual((before['gold'], after['gold']), (11, 8))
        self.assertEqual(facing['operator'], '异客')

    def test_visible_bonds_and_short_name(self):
        file = ROOT / '.runtime/live-steps/1797747863353.png'
        if not file.exists():
            self.skipTest('round ten sample unavailable')
        shop = live_vision.scan(Vision(), normalized(file.read_bytes())[0])
        self.assertEqual((shop['round'],shop['gold'],shop['slots']), (10,13,0))
        self.assertEqual(shop['cards'][2], {'name':'W','cost':3,'x':527,'y':610})
        self.assertEqual(shop['visibleBonds'], {'萨尔贡':22,'聚合':12,'灵巧':10,'奥术':3})

    def test_tactics_equipment_and_in_battle_bonds(self):
        folder = ROOT / '.runtime/live-steps'
        files = [folder / f'{n}.png' for n in (1797748630165, 1797748692107, 1797749960614)]
        if not all(f.exists() for f in files):
            self.skipTest('local tactics or battle samples unavailable')
        v = Vision()
        tactics, equipment, battle = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        self.assertEqual([t['text'] for t in tactics['tactics']], ['列装','整备','歌蕾蒂娅的盟誓'])
        self.assertEqual((equipment['scene'], equipment['item']), ('equipment', '随身身份牌'))
        self.assertEqual((battle['scene'],battle['round']), ('battle',12))
        self.assertEqual(battle['visibleBonds'], {'萨尔贡':68,'灵巧':56,'聚合':43,'奥术':33})

    def test_final_assault_bench_warning(self):
        file = ROOT / '.runtime/live-steps/1797750165192.png'
        if not file.exists():
            self.skipTest('final assault sample unavailable')
        z = live_vision.scan(Vision(), normalized(file.read_bytes())[0])
        self.assertEqual((z['round'], z['hp'], z['gold']), (14,20,11))
        self.assertEqual(z['cards'][2]['name'], 'W')
        self.assertIn('无法放置', z['benchWarning'])
        self.assertIn(z['benchWarning'], [t['text'] for t in z['texts']])

    def test_main_and_hidden_require_confirmed_round_label(self):
        frame = np.zeros((720,1280,3), np.uint8)

        def summary(count, reread, title='模拟完成', passed='通过回合', level='规程等级15'):
            values = {(152,184,246,78):title, (199,145,123,43):level,
                      (45,267,105,37):passed, (36,300,118,80):reread}
            lines = [dict(x=279,y=224,text=title), dict(x=260,y=167,text=level),
                     dict(x=97,y=286,text=passed), dict(x=96,y=337,text=count),
                     dict(x=225,y=476,text='private'), dict(x=98,y=520,text='15')]

            class Reader:
                def read(self, _, roi, threshold):
                    return values.get(roi, '')

            with patch.object(live_vision, '_texts', return_value=lines):
                return live_vision.scan(Reader(), frame)

        main = summary('14', '14')
        self.assertTrue(main['confirmed'])
        self.assertEqual(main['outcome'], 'main')
        self.assertFalse(any(t['text']=='private' for t in main['texts']))
        self.assertEqual(summary('15','15')['outcome'], 'hidden')
        self.assertEqual(summary('13','13',title='模拟中断')['outcome'], 'loss')
        for untrusted in [summary('14','15'), summary('15','14'), summary('15','15',passed='规程等级'),
                          summary('15','15',level=''), summary('15','15',title='模拟中断'), summary('13','13')]:
            self.assertFalse(untrusted['confirmed'])
            self.assertIsNone(untrusted['outcome'])

    def test_interrupted_shifted_label_and_missing_thin_digits(self):
        frame = np.zeros((720,1280,3), np.uint8)
        values = {(152,184,246,78): '模拟中断', (199,145,123,43): '规程等级17',
                  (108,267,114,37): '通过回合', (99,300,130,80): '11', (116,302,94,76): '11'}
        lines = [dict(x=279,y=224,text='模拟中断'), dict(x=260,y=167,text='规程等级17'),
                 dict(x=164,y=286,text='通过回合')]

        class Reader:
            def read(self, _, roi, threshold):
                return values.get(roi, '')

        def check():
            return live_vision._settlement(Reader(), frame, dict(texts=lines))

        self.assertEqual((check()['outcome'], check()['round']), ('loss', 11))
        values[116,302,94,76] = '13'
        self.assertFalse(check()['confirmed'])
        values[116,302,94,76] = '11'
        lines.append(dict(x=132,y=334,text='13'))
        self.assertFalse(check()['confirmed'])
        values[99,300,130,80] = '13'
        self.assertEqual(check()['round'], 13)
        lines[-1]['text']='尚13'
        self.assertFalse(check()['confirmed'])
        values[116,302,94,76]='13'
        self.assertEqual((check()['outcome'], check()['round']), ('loss', 13))
        for wrong in ['尚12','113','尚14','第13回合']:
            lines[-1]['text']=wrong
            self.assertFalse(check()['confirmed'])
        lines[-1]['text']='尚13'
        lines.append(dict(x=150,y=338,text='12'))
        self.assertFalse(check()['confirmed'])

    def test_final_assault_to_result_offline(self):
        folder = ROOT / '.runtime/live-steps'
        files = [folder / f'{n}.png' for n in (1797751799892,1797751805150,1797751815184,1797751820088)]
        if not all(f.exists() for f in files):
            self.skipTest('local final result samples unavailable')
        v = Vision()
        battle, end, transition, summary = [live_vision.scan(v, normalized(f.read_bytes())[0]) for f in files]
        self.assertEqual(battle['scene'], 'battle')
        self.assertEqual(battle['visibleBonds'], {'萨尔贡':98,'灵巧':76,'聚合':71,'奥术':49})
        self.assertEqual((end['scene'],end['round']), ('battle_end',14))
        self.assertFalse(end['confirmed'])
        self.assertEqual(transition['scene'], 'unknown')
        self.assertEqual([summary[k] for k in ('scene','level','round','outcome','confirmed')],
                         ['result',15,14,'main',True])
