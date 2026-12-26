"""Offline confirmation-color replay, independent of ADB and ArkHarness.

Run this file with --stats to print the observed score ranges. The score is
the number of matching RGB pixels in the confirmation crop. Results apply
to the 1280x720 Chinese client frames in this recording.
"""
import ast
from collections import Counter
import json
from pathlib import Path
import sys
import unittest

import cv2 as cv
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / '.runtime/court-mumu-01'
COLUMNS = (203, 365, 527, 689, 851, 1013)
SLOT_COUNT = {1: 4, 2: 5, 3: 5, 4: 6, 5: 6, 6: 6}
ANCHOR_Y = 617
JITTER = 5


def settings():
    # Importing the live launcher would initialize the controller and load
    # external settings. Extract only the literal color override from its AST.
    source = (ROOT / 'tools/ladder_worker.py').read_text(encoding='utf-8-sig')
    fn = next(s for s in ast.parse(source).body if isinstance(s, ast.FunctionDef)
              and s.name == 'calibrated')
    for d in ast.walk(fn):
        if isinstance(d, ast.Dict):
            for key, value in zip(d.keys, d.values):
                if isinstance(key, ast.Constant) and key.value == 'InScene.PurchaseConfirmation':
                    if isinstance(value, ast.Dict):
                        return ast.literal_eval(value)
                    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == 'dict':
                        return {k.arg: ast.literal_eval(k.value) for k in value.keywords}
    raise AssertionError('Missing literal InScene.PurchaseConfirmation override')


def score_grid(image, x, cfg, base_size=1):
    # Maa anchors the original 1x1 point at (x, 617). Also exercise the
    # conservative 97x30 crop by omitting that one-pixel extent.
    dx, dy, dw, dh = cfg['roi_offset']
    w, h = dw+base_size, dh+base_size
    left, top = x+dx-JITTER, ANCHOR_Y+dy-JITTER
    roi = image[top:top+h+2*JITTER, left:left+w+2*JITTER]
    if left < 0 or top < 0 or roi.shape[:2] != (h+2*JITTER, w+2*JITTER):
        raise AssertionError('calibrated crop and jitter exceed normalized frame')
    # OpenCV images are BGR, the ArkHarness rule is RGB.
    mask = cv.inRange(roi, tuple(reversed(cfg['lower'])), tuple(reversed(cfg['upper'])))
    integral = cv.integral(mask)
    return (integral[h:, w:] + integral[:-h, :-w] -
            integral[h:, :-w] - integral[:-h, w:]) // 255


def replay():
    path = ARCHIVE / 'log.jsonl'
    if not path.is_file():
        raise unittest.SkipTest('N15 archive unavailable')
    rows = [json.loads(s) for s in path.read_text(encoding='utf8').splitlines() if s.strip()]
    # The last reviewed observation supersedes an earlier parse of that frame.
    seen = {r['frame']: r['observation'] for r in rows if r.get('observation')}
    actions = {r['before']: r['gesture'] for r in rows if r.get('before') and r.get('gesture')}
    cfg = settings()
    per_column = Counter()
    scores = {'positive': [], 'negative': [], 'upgradeOverlap': []}
    shifts = {'positive': [], 'negative': []}
    thin, wrong, wrong_columns = [], [], []
    frames = receipts = upgrades = 0
    for frame, obs in seen.items():
        if obs['scene'] != 'shop':
            continue
        image = cv.imread(str(ARCHIVE / (frame+'.png')))
        if image is None or image.shape != (720, 1280, 3):
            raise AssertionError('invalid shop frame '+frame)
        frames += 1
        cols = COLUMNS[-SLOT_COUNT[obs['shop']]:]
        selected = (obs.get('confirm') or {}).get('x')
        if selected is not None:
            if selected in cols:
                per_column[selected] += 1
                if frame in actions:
                    assert actions[frame] == [selected, 682]
                    receipts += 1
            else:
                assert abs(selected-obs['upgrade']['x']) <= 1
                upgrades += 1
        for x in COLUMNS:
            grid = score_grid(image, x, cfg)
            n = int(grid[JITTER, JITTER])
            if x not in cols:
                if n >= cfg['count']:
                    wrong_columns.append([frame, x])
                    scores['upgradeOverlap'].append(n)
                continue
            role = 'positive' if x == selected else 'negative'
            scores[role].append(n)
            shifts[role].extend((int(grid.min()), int(grid.max())))
            if role == 'positive':
                thin.append(int(score_grid(image, x, cfg, base_size=0)[JITTER, JITTER]))
                bgr = {**cfg, 'lower': cfg['lower'][::-1], 'upper': cfg['upper'][::-1]}
                wrong.append(int(score_grid(image, x, bgr)[JITTER, JITTER]))

    def span(values):
        return [min(values), max(values)] if values else []

    def count(values):
        return sum(n >= cfg['count'] for n in values)

    return dict(frames=frames, settings=cfg, purchaseFrames=sum(per_column.values()),
                perColumn=dict(per_column), verifiedTaps=receipts, upgrades=upgrades,
                negatives=len(scores['negative']), truePositive=count(scores['positive']),
                falsePositive=count(scores['negative']), center={k: span(v) for k, v in scores.items()},
                jitter={k: span(v) for k, v in shifts.items()}, offsetOnlyPositive=span(thin),
                wrongChannels=count(wrong), invalidColumns=wrong_columns)


class LadderCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = replay()

    def test_confirmation_coverage(self):
        s = self.stats
        self.assertEqual((s['frames'], s['purchaseFrames'], s['verifiedTaps']), (336, 40, 39))
        self.assertEqual(s['perColumn'], dict(zip(COLUMNS, (6, 5, 5, 11, 10, 3))))
        self.assertEqual(s['truePositive'], s['purchaseFrames'])
        self.assertEqual((s['negatives'], s['falsePositive']), (1843, 0))

    def test_per_pixel_offsets(self):
        s = self.stats
        count = s['settings']['count']
        self.assertGreaterEqual(s['jitter']['positive'][0], count)
        self.assertLess(s['jitter']['negative'][1], count)
        self.assertGreaterEqual(s['offsetOnlyPositive'][0], count)
        self.assertEqual(s['wrongChannels'], 0)

    def test_blind_six_column_scan_can_hit_upgrade_button(self):
        self.assertEqual(self.stats['upgrades'], 5)
        self.assertEqual(self.stats['invalidColumns'], [
            ['1797767466344', 365], ['1797767752860', 203], ['1797768054697', 203]])


if __name__ == '__main__':
    if sys.argv[1:] == ['--stats']:
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
    else:
        unittest.main()
