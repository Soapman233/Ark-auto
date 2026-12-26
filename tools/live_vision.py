"""Read-only full-screen OCR and shop observations for normalized MuMu frames."""
import re
from unicodedata import normalize

import cv2 as cv
import numpy as np
import onnxruntime as ort

if __package__:
    from .field_vision import MAA
else:
    from field_vision import MAA


def _texts(v, im):
    if not hasattr(v, '_live_detector'):
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        opts.inter_op_num_threads = 1
        v._live_detector = ort.InferenceSession(str(MAA / 'resource/PaddleOCR/det/inference.onnx'),
                                                opts, providers=['CPUExecutionProvider'])
    det = v._live_detector
    inp = cv.resize(im, (1280, 736)).astype(np.float32) / 255
    inp -= np.array([.485, .456, .406], np.float32)
    inp /= np.array([.229, .224, .225], np.float32)
    prob = det.run(None, {det.get_inputs()[0].name: inp.transpose(2, 0, 1)[None]})[0][0, 0]
    regions = cv.findContours((prob > .30).astype(np.uint8), cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]
    lines = []
    for contour in regions:
        x, y, w, h = cv.boundingRect(contour)
        if min(w, h) < 3 or max(w, h) < 9 or w > h * 30:
            continue
        pad = round(.7 * w * h / (w + h))
        x1, x2 = max(0, x - pad), min(1280, x + w + pad)
        y1, y2 = max(0, round((y-pad)*720/736)), min(720, round((y+h+pad)*720/736))
        text = v.read(im, (x1, y1, x2-x1, y2-y1), .74)
        if text:
            lines.append(dict(text=text, x=(x1+x2)//2, y=(y1+y2)//2, w=x2-x1, h=y2-y1))
    return sorted(lines, key=lambda r: (r['y'], r['x']))


def _badges(im):
    # Symmetric highlights on the hexagonal price tag survive both gray and gold states.
    # Locate each independently so bought cards and changes in shop size leave no phantom cards.
    gray = cv.cvtColor(im[520:547, :1110], cv.COLOR_BGR2GRAY).astype(np.float32)
    xs = np.arange(22, 1090)
    points = [(6, 13), (9, 16), (12, 16), (15, 16), (18, 13)]
    sides = [np.mean([gray[y, xs+s*d] - gray[y, xs+s*8] for y, d in points], axis=0) for s in (-1, 1)]
    score = np.minimum(*sides)
    found = []
    for j in np.argsort(-score):
        if score[j] < 45:
            break
        if all(abs(xs[j]-x) > 90 for x in found):
            found.append(int(xs[j]))
    return sorted(found)


def _facing(im):
    # Perspective shifts the upper and lower tips. Use the intersection of the diagonals.
    white = cv.inRange(im, (185, 185, 185), (255, 255, 255))
    white = cv.morphologyEx(white, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    for p in cv.findContours(white, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)[0]:
        if not 38000 < cv.contourArea(p) < 160000:
            continue
        a = cv.approxPolyDP(p, 14, True).reshape(-1, 2)
        if len(a) != 4 or not cv.isContourConvex(a):
            continue
        top, bottom = a[a[:, 1].argmin()], a[a[:, 1].argmax()]
        left, right = a[a[:, 0].argmin()], a[a[:, 0].argmax()]
        if abs(left[1]-right[1]) > 16 or right[0]-left[0] < 280 or bottom[1]-top[1] < 215:
            continue
        y = (left[1] + right[1]) / 2
        x = np.interp(y, [top[1], bottom[1]], [top[0], bottom[0]])
        return {'x': round(float(x)), 'y': round(float(y))}


def _shop_level(v, im, x):
    # MAA's Chinese recognizer can mistake a single isolated "I" for a punctuation mark.
    # Count the tall vertical stems even when the level panel is grayed out.
    if x >= 40:
        roi = cv.cvtColor(im[582:629, x-39:x+39], cv.COLOR_BGR2GRAY)
        mask = (roi > .82 * roi.max()).astype(np.uint8)
        stats = cv.connectedComponentsWithStats(mask)[2][1:]
        glyphs = [(u, w, h, n) for u, _, w, h, n in stats if 27 <= h <= 39 and n > 110]
        stems = [u for u,w,h,n in glyphs if 5 <= w <= 12 and n > w*h*.8]
        vee = [u for u,w,h,n in glyphs if 28 <= w <= 39 and .3*w*h < n < .58*w*h]
        if len(stems) == len(glyphs) and 1 <= len(stems) <= 3 and abs(np.mean(stems)-35) < 5:
            return len(stems)
        if len(vee) == 1 and len(stems)+1 == len(glyphs) <= 2:
            if not stems:
                return 5
            return 4 if stems[0] < vee[0] else 6
    numerals = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6}
    for rect in ((x-46, 578, 92, 54), (x-29, 578, 58, 53), (x-21, 580, 40, 47)):
        if rect[0] >= 0:
            roman = normalize('NFKC', v.read(im, rect, .64)).upper().replace('1', 'I')
            if roman in numerals:
                return numerals[roman]


def _visible_bonds(v, im):
    # The horizontal strip can be clipped or scrolled. Never infer a total from it.
    strip = cv.cvtColor(im[62:113, 337:949], cv.COLOR_BGR2HSV)
    mask = cv.inRange(strip, (70, 145, 115), (94, 255, 255))
    active = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    bonds = {}
    for u, _, w, h, n in cv.connectedComponentsWithStats(active)[2][1:]:
        if not (42 <= w <= 56 and h >= 41 and n > 1050):
            continue
        x = 337 + int(u+w//2)
        label = v.read(im, (x-31, 113, 62, 21), .83).replace('奧', '奥')
        if not re.fullmatch('[一-鿿]{2,5}', label) or label == '独行':
            continue
        digits = v.read(im, (x-18, 97, 36, 19), .85)
        if re.fullmatch(r'[0-9]{1,3}', digits) and v.read(im, (x-17, 98, 34, 18), .82) == digits:
            bonds[label] = int(digits)
    return bonds


def _settlement(v, im, result):
    """Require exact agreement between the summary labels and dedicated OCR crops."""
    # Exclude the lower-left player identification panel from returned OCR text.
    result['texts'] = [t for t in result['texts'] if not (t['x'] < 650 and 419 < t['y'] < 593)]
    result.update(scene='result', outcome=None, confirmed=False)

    def checked(pattern, rect):
        x, y, w, h = rect
        matches = {t['text'] for t in result['texts'] if x <= t['x'] <= x+w and y <= t['y'] <= y+h
                   and re.fullmatch(pattern, t['text'])}
        if len(matches) == 1:
            text = matches.pop()
            if v.read(im, rect, .93) == text:
                return text

    title = checked('模拟完成|模拟中断', (152, 184, 246, 78))
    level = checked(r'规程等级(?:[1-9]|1[0-9]|20)', (199, 145, 123, 43))
    passed = checked('通过回合', (45, 267, 105, 37))
    count = checked(r'[0-9]|1[0-5]', (36, 300, 118, 80))
    if title == '模拟中断' and not passed:
        # The interrupted layout centers its red round count in a wider column.
        # Full-frame OCR can omit the two narrow strokes of 11 entirely.
        passed = checked('通过回合', (108, 267, 114, 37))
        count = checked(r'[0-9]|1[0-3]', (99, 300, 130, 80))
        if passed and not count:
            # The red border may merge with the detected number (e.g. 尚13).
            # Accept a single CJK border glyph only with two matching crops.
            tokens = [t['text'] for t in result['texts']
                      if 99 <= t['x'] <= 229 and 300 <= t['y'] <= 380]
            wide = v.read(im, (99, 300, 130, 80), .93)
            tight = v.read(im, (116, 302, 94, 76), .93)
            if (wide == tight and re.fullmatch(r'[0-9]|1[0-3]', wide or '')
                    and (not tokens or (len(tokens)==1 and
                         re.fullmatch(r'[\u4e00-\u9fff]'+wide, tokens[0])))):
                count = wide
    if level:
        result['level'] = int(level[4:])
    if not all((title, level, passed, count)):
        return result
    result['round'] = int(count)
    if title == '模拟完成' and count in ('14', '15'):
        result.update(confirmed=True, outcome='hidden' if count == '15' else 'main')
    elif title == '模拟中断' and int(count) < 14:
        result.update(confirmed=True, outcome='loss')
    return result


def scan(v, im, *, texts=None):
    if im.shape != (720, 1280, 3):
        raise ValueError('需要归一化 1280×720 BGR 画面')
    texts = _texts(v, im) if texts is None else list(texts)

    def find(label, x1=0, y1=0, x2=1280, y2=720):
        for t in texts:
            if label in t['text'] and x1 <= t['x'] <= x2 and y1 <= t['y'] <= y2:
                return {'x': t['x'], 'y': t['y']}

    def button(label, roi):
        x, y, w, h = roi
        hit = find(label, x, y, x+w, y+h)
        if not hit and v.read(im, roi, .93) == label:
            hit = {'x': x + w//2, 'y': y + h//2}
            texts.append(dict(text=label, **hit, w=w, h=h))
        return hit

    def number(low, high, *regions):
        for roi in regions:
            value = normalize('NFKC', v.read(im, roi, .88))
            if re.fullmatch('[0-9]{1,3}', value) and low <= int(value) <= high:
                return int(value)
        # The recognizer splits the probability of a single zero over 0/O/。 .
        # Only count it in numeric boxes where two distinct crops agree.
        if low == 0 and len(regions) > 1:
            zeros = ('0', 'O', 'o', '。', '〇')
            if sum(v.read(im, roi, .38) in zeros for roi in regions) >= 2:
                return 0

    def funds():
        return number(0, 999, (1175, 513, 48, 31), (1180, 512, 40, 32), 'ShopGoldWideOcr', 'ShopGoldOcr')

    def slots(y):
        # A thin zero often gets very low OCR confidence. Its central hole is much
        # larger than either opening of 8 or the lower opening of 6.
        gray = cv.cvtColor(im[y+1:y+25, 1248:1271], cv.COLOR_BGR2GRAY)
        contours, tree = cv.findContours((gray > 145).astype(np.uint8), cv.RETR_TREE, cv.CHAIN_APPROX_SIMPLE)
        if len(contours)==2 and tree[0, 1, 3] == 0 and 70 <= cv.contourArea(contours[1]) <= 100:
            _, _, w, h = cv.boundingRect(contours[0])
            if 10 <= w <= 12 and 12 <= h <= 15 and v.read(im, (1245, y+1, 23, 23), .30) in ('0','O','o','。','〇'):
                return 0
        return number(0, 20, (1247, y-1, 26, 28), (1245, y+1, 23, 23), (1251, y, 20, 28), (1241, y, 24, 28))

    def operator():
        return v.read(im, 'DragNameOcr') or next((t['text'] for t in texts
            if 15 <= t['x'] <= 185 and 183 <= t['y'] <= 210 and re.fullmatch(r'[\w.·\-一-鿿]{1,14}', t['text'])), None)

    def cost(x):
        return number(0, 99, (x-11, 522, 23, 21), (x-15, 520, 30, 28), (x-9, 522, 20, 21))

    ready = find('准备就绪', 1080, 60, 1280, 170)
    refresh = find('刷新', 1100, 406, 1280, 502)
    freeze = find('冻结', 940, 406, 1140, 502)
    collapse = find('收起', 1100, 620)
    if (collapse or refresh) and not ready:
        ready = button('准备就绪', (1125, 85, 140, 60))
    if ready and collapse and not refresh:
        refresh = button('刷新', (1193, 441, 53, 36))
    confirm = next(({'x': t['x'], 'y': t['y']} for t in texts
                    if t['text'] in ('确认购买', '确认升级', '确认选择', '确认', '确定') and t['y'] > 410), None)
    result = dict(scene='unknown', texts=texts, round=None, hp=None, gold=None, slots=None, shop=None,
                  cards=[], upgrade=None, ready=ready, refresh=refresh, freeze=freeze, collapse=collapse,
                  confirm=confirm)
    if find('模拟完成', 0, 100, 565, 370) or find('模拟中断', 0, 100, 565, 370):
        return _settlement(v, im, result)
    for header, scene, key in [('悬赏决策', 'bounty', 'bounties'), ('战术决策', 'tactics', 'tactics')]:
        if find(header, 100, 0, 880, 195):
            result['scene'] = scene
            result[key] = sorted((t for t in texts if 245 < t['y'] < 330 and re.search('[一-鿿]', t['text'])),
                                 key=lambda t: t['x'])
            return result
    if ready or find('回合', 300, 0, 550, 85) or find('休息一下', 520, 0, 818, 80):
        result['round'] = number(1, 15, 'ShopRoundOcr', (478, 18, 37, 30))
        result['hp'] = number(0, 99, (787, 19, 38, 27), (790, 19, 33, 30))
    if find('卫戍完成', 350, 295, 930, 538):
        result.update(scene='battle_end', confirmed=False)
        return result
    if find('拖拽至此售出', 1060, 585) or find('点击取消'):
        center = _facing(im)
        result.update(scene='facing' if center or find('点击取消') else 'deploy',
                      facing=center, cancel=find('点击取消'), operator=operator(),
                      gold=funds())
        return result
    prompt = next((phrase for phrase in ('确认准备', '临时整备区', '资金将在', '战斗将重新进行', '是否', '取消')
                   if find(phrase, 230, 185, 1050, 540)), None)
    if prompt:
        result.update(scene='popup', popup=prompt)
        return result
    expand = find('展开', 1090, 620)
    if ready and expand and find('销毁', 360, 140, 924, 510):
        result.update(scene='equipment', item=operator(), expand=expand, gold=funds(), slots=slots(453))
        return result
    if ready and expand and find('出售', 360, 140, 924, 510):
        result.update(scene='inspect', operator=operator(),
                      expand=expand, gold=funds(), slots=slots(453))
        return result
    if not (ready and (collapse or refresh)):
        progress = any(360 <= t['x'] <= 545 and t['y'] <= 60 and re.fullmatch(r'\d{1,3}/\d{1,3}', t['text'])
                       for t in texts)
        if find('查看', 1090, 480, 1230, 585) and (find('回合', 300, 0, 550, 85) or
                                         (progress and find('规程等级', 80, 0, 230, 70))):
            result.update(scene='battle', visibleBonds=_visible_bonds(v, im))
            if progress:
                result['hp'] = number(0, 99, (787, 19, 38, 27), (790, 19, 33, 30))
            match = re.search(r'回合(\d{1,2})', v.read(im, 'BattleRound'))
            if match and 1 <= int(match[1]) <= 15:
                result['round'] = int(match[1])
        return result
    result.update(scene='shop', gold=funds(), slots=slots(377), visibleBonds=_visible_bonds(v, im))
    # The translucent red warning is occasionally missed by the full-frame detector.
    strip = im[484:516, 450:867].astype(np.int16)
    if np.mean(strip[:, :, 2] - strip[:, :, 1]) > 42:
        warning = v.read(im, (447, 483, 427, 34), .88)
        if '无法放置' in warning or '将被清空' in warning:
            result['benchWarning'] = warning
            if not find(warning, 380, 470, 900, 522):
                texts.append(dict(text=warning, x=660, y=500, w=427, h=34))
    maxed = find('满级', 0, 634, 510, 697)
    pending = find('确认升级', 0, 634, 510, 697)
    upgrade = maxed or pending or find('升级', 0, 634, 510, 697) or find('LEVEL', 0, 550, 510, 590)
    centers = _badges(im)
    if upgrade:
        x = next((c for c in centers if abs(c-upgrade['x']) < 10), upgrade['x'])
        if not maxed:
            result['upgrade'] = {'x': x, 'y': pending['y'] if pending else 660, 'cost': cost(x)}
        else:
            result['maxed'] = True
        result['shop'] = _shop_level(v, im, x)
        if pending and result['shop'] and result['shop'] >= 2:
            result['upgradePreview'] = result['shop']
            result['shop'] -= 1
    for x in centers:
        if x < 58 or (upgrade and abs(x-upgrade['x']) < 40):
            continue
        name = v.read(im, (x-50, 669, 113, 30), .85)
        if not name:
            name = next((t['text'] for t in texts if 676 <= t['y'] <= 697 and abs(t['x']-x) < 55), '')
        if (not name or name.lower().endswith('w')) and v.read(im, (x-50, 669, 26, 26), .88).upper() == 'W':
            name = 'W'
        # Card decorations sometimes add a trailing dot. Keep separators inside actual names.
        name = name.strip('·.。_-,，')
        if name == 'w':
            name = 'W'
        if '确认购买' in name:
            result['confirm'] = {'x': x, 'y': 684}
            if not find('确认购买', x-55, 645, x+55):
                texts.append(dict(text='确认购买', x=x, y=684, w=113, h=30))
        elif name not in ('升级', '购买', '售罄', '确认升级', '已满级', '满级') and re.fullmatch(r'[\w.·\-一-鿿]{1,14}', name):
            result['cards'].append(dict(name=name, cost=cost(x), x=x, y=610))
    if find('确认购买', 0, 645):
        result['operator'] = operator()
    return result
