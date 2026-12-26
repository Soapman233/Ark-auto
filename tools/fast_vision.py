"""Local OCR fast path for the normalized Chinese shop. No device access.

Calls that need every line of flavor text should use live_vision.scan directly.
Here texts covers controls, card names, level and action checks. Anything outside
the recognized layout uses the original full-screen detector.
"""
import re
from collections import OrderedDict

import cv2 as cv
import numpy as np

if __package__:
    from . import live_vision as live
else:
    import live_vision as live


class _Reader:
    """Reuse only byte-identical crops with identical dimensions and threshold."""
    def __init__(self, v):
        self.v = v
        self.regions = v.regions
        self.cache = OrderedDict()
        self.hits = self.misses = self.fast = self.slow = 0

    def read(self, im, box, threshold=.85):
        x, y, w, h = self.regions[box] if isinstance(box, str) else box
        key = (w, h, threshold, im[y:y+h, x:x+w].tobytes())
        if key in self.cache:
            self.hits += 1
            self.cache.move_to_end(key)
            return self.cache[key]
        value = self.v.read(im, box, threshold)
        self.misses += 1
        self.cache[key] = value
        if len(self.cache) > 512:
            self.cache.popitem(last=False)
        return value


def _line(value, roi):
    x, y, w, h = roi
    return dict(x=x+w//2, y=y+h//2, w=w, h=h, text=value)


_READY = (1161, 100, 84, 30)
_PANEL = (1155, 655, 75, 36)
_LEVEL = (103, 14, 124, 37)
_LEVEL_RE = r'规程等级(?:[1-9]|1[0-9]|20)'


def _operator(v, im, z):
    key = 'item' if z['scene'] == 'equipment' else 'operator'
    name = z.get(key)
    # The broad MAA crop sometimes includes an R from the portrait. Require
    # two independent narrower crops to agree before removing that letter.
    if not name or re.fullmatch('[一-鿿]{1,4}R', name):
        short = v.read(im, (13, 181, 108, 34), .90)
        if (re.fullmatch('[一-鿿]{1,4}', short) and (not name or name == short+'R')
                and v.read(im, (15, 180, 104, 34), .90) == short):
            z[key] = name = short
    if name:
        z['texts'].append(_line(name, v.regions['DragNameOcr']))
    return name


def _sell_button(im):
    # Require a single isolated rectangular sell/destroy button, then OCR it.
    area = cv.cvtColor(im[:520, 200:1100], cv.COLOR_BGR2HSV)
    yellow = cv.inRange(area, (15, 165, 138), (24, 255, 255))
    red = cv.bitwise_or(cv.inRange(area, (170, 140, 100), (179, 255, 255)),
                        cv.inRange(area, (0, 140, 100), (8, 255, 255)))
    buttons = []
    for color, action in [(yellow, '出售'), (red, '销毁')]:
        mask = cv.morphologyEx(color, cv.MORPH_CLOSE, np.ones((4, 4), np.uint8))
        mask = cv.morphologyEx(mask, cv.MORPH_OPEN, np.ones((11, 11), np.uint8))
        for x, y, w, h, n in cv.connectedComponentsWithStats(mask)[2][1:]:
            if 68 < w < 99 and 50 < h < 77 and n > 2100:
                roi = (int(200+x+w//2-24), int(y+34), 48, 24)
                buttons.append((roi, action))
    return buttons[0] if len(buttons) == 1 else None


def _detail(v, im):
    # Facing uses a dimmed header and bright sell chute. The cancel label is
    # perspective-dependent; the projection is only used to place an OCR crop.
    expand = (1169, 660, 48, 28)
    label = v.read(im, expand, .90)
    if label == '展开':
        button = _sell_button(im)
        if not button:
            return
        roi, action = button
        if v.read(im, roi, .88) != action:
            return
        scene = 'inspect' if action == '出售' else 'equipment'
        texts = [_line(label, expand), _line(action, roi)]
    else:
        chute = (1120, 632, 136, 39)
        if v.read(im, chute, .90) != '拖拽至此售出':
            return
        center = live._facing(im)
        if not center:
            return
        x, y = center['x'], center['y']
        cx = x-round(142+.064*(x-459)+.08*(y-428))
        cy = y-round(117+.115*(y-428))
        cancel = (cx-36, cy-11, 72, 22)
        if cx < 36 or cy < 11 or v.read(im, cancel, .87) != '点击取消':
            return
        scene = 'facing'
        texts = [_line('拖拽至此售出', chute), _line('点击取消', cancel)]
    for roi, pattern in [(_READY, '准备就绪'), (_LEVEL, _LEVEL_RE)]:
        value = v.read(im, roi, .90)
        if not re.fullmatch(pattern, value):
            return
        texts.append(_line(value, roi))
    z = live.scan(v, im, texts=texts)
    if z['scene'] == scene and z['gold'] is not None and _operator(v, im, z):
        return z


def _shop(v, im):
    # Require a sharp, lit ready button plus the normal, expanded shop controls.
    # The dimmed inspect view, loading fades and dialog overlays cannot qualify.
    button = im[100:128, 1160:1245]
    if cv.countNonZero(cv.inRange(button, (125, 140, 0), (255, 255, 75))) < 1300:
        return
    if cv.Laplacian(button, cv.CV_32F).std() < 50:
        return
    centers = live._badges(im)
    if not centers or any(x not in (63, 225, 387, 203, 365, 527, 689, 851, 1013) for x in centers):
        return
    # At low gold the gray upgrade badge can disappear. Confirm its label.
    ux = centers[0] if centers[0] in (63, 225, 387) else next(
        (x for x in (63, 225, 387) if x < centers[0] and v.read(im, (x-30, 561, 60, 25), .88) == 'LEVEL'), None)
    if ux is None:
        return
    boxes = [
        (_READY, '准备就绪'),
        (_PANEL, '收起.?'),
        ((1193, 441, 53, 36), '刷新'),
        ((1040, 442, 56, 32), '冻结'),
        (_LEVEL, _LEVEL_RE),
        ((ux-42, 640, 84, 42), '升级|已满级|确认升级'),
    ]
    texts = []
    for roi, pattern in boxes:
        label = v.read(im, roi, .90)
        if not re.fullmatch(pattern, label):
            return
        if label == '确认升级':
            roi = (ux-42, 654, 84, 42)
            if v.read(im, roi, .90) != label:
                return
        texts.append(_line(label, roi))
    counter = (443, 18, 74, 30)
    banner = v.read(im, counter, .85)
    if banner:
        texts.append(_line(banner, counter))
    free = (1155, 419, 83, 25)
    if cv.countNonZero(cv.inRange(im[419:444, 1155:1238], (95, 100, 0), (255, 255, 120))) > 60:
        label = v.read(im, free)
        if 'FREE' in label:
            texts.append(_line(label, free))
    cards = [x for x in centers if x != ux]
    for x in cards:
        roi = (x-50, 669, 113, 30)
        name = v.read(im, roi)
        if not name:
            # Tight crop for short names such as 折桠 or 青枳.
            glyphs = im[672:698, x-49:x+63]
            for light in (146, 112):
                u, y, w, h = cv.boundingRect(cv.inRange(glyphs, (light,)*3, (255,)*3))
                if not (8 <= w <= 108 and 10 <= h <= 23):
                    continue
                roi = (x-52+u, 669+y, w+6, h+6)
                name = v.read(im, roi, .90)
                if name:
                    break
        if not name:
            return
        texts.append(_line(name, roi))
    z = live.scan(v, im, texts=texts)
    if z['scene'] != 'shop' or any(z[k] is None for k in ('hp', 'gold', 'slots', 'shop')):
        return
    # In the hidden round only, both the full banner and the digit crop show ??.
    if z['round'] is None:
        if banner not in ('回合??', '回合？？') or v.read(im, 'ShopRoundOcr', .88) not in ('??', '？？'):
            return
        z.update(round=15, hiddenCounter=True)
    if z['upgrade'] and z['upgrade']['cost'] is None:
        return
    selected = z.get('confirm')
    if selected and selected['x'] != ux:
        if not _operator(v, im, z) or selected['x'] not in cards:
            return
        cards.remove(selected['x'])
    if [c['x'] for c in z['cards']] != cards or any(c['cost'] is None for c in z['cards']):
        return
    return z


def scan(v, im):
    """Same structured observations as live_vision.scan for action selection."""
    if im.shape != (720, 1280, 3) or not hasattr(v, 'regions'):
        return live.scan(v, im)
    if not hasattr(v, '_fast_ocr'):
        v._fast_ocr = _Reader(v)
    reader = v._fast_ocr
    # A prompt can cover the board before its background blur reaches the
    # ready button. Reject opaque or near-black center panels independently.
    center = cv.cvtColor(im[212:420, 460:890], cv.COLOR_BGR2GRAY)
    histogram = np.bincount(center.ravel())
    if histogram[:30].sum() > center.size * .45 or histogram.max() > center.size * .40:
        reader.slow += 1
        return live.scan(v, im)
    z = _shop(reader, im)
    if z is None and cv.Laplacian(im[100:128, 1160:1245], cv.CV_32F).std() > 32:
        z = _detail(reader, im)
    if z is not None:
        reader.fast += 1
        z['texts'].sort(key=lambda t: (t['y'], t['x']))
        return z
    reader.slow += 1
    return live.scan(v, im)
