"""Local recognizer. Use the MAA v6.23.5 Chinese resources, never its farming task."""
import json
import os
import re
from pathlib import Path

import cv2 as cv
import numpy as np
import onnxruntime as ort

MAA = Path(os.environ.get('ARK_MAA', Path.home() / 'Desktop' / 'MAA-v6.9.2-win-x64'))


def normalized(png):
    if png[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('未收到 PNG 画面')
    image = cv.imdecode(np.frombuffer(png, np.uint8), cv.IMREAD_COLOR)
    if image is None:
        raise ValueError('截图无法解码')
    h, w = image.shape[:2]
    if h < 720 or w * 9 != h * 16:
        raise ValueError('当前仅支持至少 1280×720 的 16:9 横屏画面')
    return cv.resize(image, (1280, 720), interpolation=cv.INTER_AREA), w, h


class Vision:
    def __init__(self, maa=MAA):
        res = maa / 'resource'
        tasks = res / 'tasks/StrongholdProtocol/StrongholdProtocol.json'
        self.regions = {k.removeprefix('StrongholdProtocol@'): v['roi']
                        for k, v in json.loads(tasks.read_text(encoding='utf-8-sig')).items() if 'roi' in v}
        base = res / 'PaddleOCR/rec'
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        opts.inter_op_num_threads = 1
        self.net = ort.InferenceSession(str(base / 'inference.onnx'), opts, providers=['CPUExecutionProvider'])
        self.symbols = [''] + (base / 'keys.txt').read_text(encoding='utf-8-sig').splitlines() + [' ']
        if len(self.symbols) != self.net.get_outputs()[0].shape[-1]:
            raise ValueError('MAA OCR 字典与模型不匹配')
        self.name = self.net.get_inputs()[0].name

    def read(self, image, box, threshold=.85):
        x, y, w, h = self.regions[box] if isinstance(box, str) else box
        region = image[y:y+h, x:x+w]
        if region.size == 0 or region.std() < 5:
            return ''
        patch = cv.resize(region, (max(16, round(w*48/h)), 48))
        data = (patch.astype('float32')/127.5 - 1).transpose(2, 0, 1)[None]
        p = self.net.run(None, {self.name: data})[0][0]
        idx = p.argmax(1)
        keep = (idx > 0) & (np.r_[-1, idx[:-1]] != idx)
        if not keep.any() or p.max(1)[keep].mean() < threshold:
            return ''
        return ''.join(self.symbols[j] for j in idx[keep]).strip().replace(' ', '')

    def observe(self, im):
        def read(rect, minimum=.85):
            return self.read(im, rect, minimum)

        def number(rect, low, high):
            text = read(rect, .92)
            if re.fullmatch(r'[0-9]{1,3}', text) and low <= int(text) <= high:
                return int(text)
            return None

        if read((1016, 18, 194, 40)) == '请选择模拟难度' and read((1080, 633, 147, 57)) == '开始模拟':
            primary = read((1000, 301, 234, 57), .95)
            secondary = read((12, 673, 120, 32), .95)
            m = re.fullmatch(r'规程等级([1-9]|1[0-9]|20)', primary)
            if m and primary == secondary:
                return 'difficulty', {'level': int(m[1]), 'hints': ['当前选择与左下角规程等级一致']}
            return 'unknown', {'hints': ['等级读数无法交叉确认']}
        if read((1095, 638, 152, 56)) == '独立模拟' and read((819, 645, 142, 46)) == '极速模拟':
            personal = read((945, 545, 101, 39)) == '个人模拟' and im[564, 916:930].mean() > 145
            return 'lobby', {'hints': ['个人模拟已选中' if personal else '未确认个人模拟']}
        if read((1028, 213, 86, 27)) == '卫戍协议' and read((1032, 238, 64, 31)) == '规程':
            return 'terminal', {'hints': ['终端显示卫戍协议·规程']}
        def level(box):
            label = re.fullmatch(r'规程等级([1-9]|1[0-9]|20)', read(box, .92))
            return {'level':int(label[1])} if label else {}

        header = read('ConfirmInfo')
        if '确认本局信息' in header:
            return 'briefing', level((130, 23, 118, 37))
        if '选择策略' in header:
            name = read('StrategyName', .93)
            obs = level((130, 23, 118, 37))
            sec = number((1127, 14, 71, 67), 0, 99)
            obs['hints'] = ['此页只代表候选，进局后须核对技能详情']
            if sec is not None:
                obs['seconds'] = sec
                obs['hints'].append(f'倒计时 {sec} 秒')
            if re.fullmatch('[一-鿿]{2,10}', name):
                obs['candidate'] = name
                obs['repriseButton'] = (name == '复奏' and read((986,366,76,37), .96) == '复奏'
                                        and read((1046,639,116,42), .96) == '确认选择')
            return 'strategy', obs
        if '确定自选编队' in header:
            return 'squad', level((130, 23, 118, 37))
        if '悬赏决策' in read('BountyTitle'):
            return 'bounty', {}
        if ('准备就绪' in read('ReadyButton') and read((1154,656,55,36)) == '收起'
                and '休息一下' in read((568,21,224,44))):
            gold = number('ShopGoldOcr', 0, 999)
            obs = {**level((120,18,110,32)), 'hp':number((787,19,38,27), 0, 99),
                   'gold': gold if gold is not None else number('ShopGoldWideOcr', 0, 999),
                   'round': number('ShopRoundOcr', 1, 15), 'slots': number('ShopSlotsOcr', 0, 20)}
            if obs['round'] is not None and 'level' in obs:
                # The first shop has four card slots. Never apply this grid to later layouts.
                if read((345,639,80,45)) == '升级' and read((360,563,56,24)) == 'LEVEL' and read((366,580,40,47)) in ('I','1'):
                    obs['shop'] = 1
                    cards = []
                    for pos in range(4):
                        name = read((477+pos*162,669,113,30), .89)
                        cost = number((516+pos*162,522,23,21), 0, 9)
                        cards.append(f'{name}（{cost}）' if cost is not None and re.fullmatch('[一-鿿]{1,7}', name) else '待核对')
                    obs['cards'] = cards
                if read((765,159,82,37), .95) == '昆图斯':
                    obs['strategy'] = '昆图斯'
                    obs['hints'] = ['从技能详情核对实际策略，第 4 回合解锁']
                else:
                    obs['hints'] = ['商店卡牌括号内为费用。未打开技能详情时不推断开局策略。']
                return 'shop', {k:v for k,v in obs.items() if v is not None}
        banner = read('BattleRound')
        m = re.search(r'回合(\d{1,2})', banner)
        if m and 1 <= int(m[1]) <= 15 and read('BattleInspect') == '查看':
            return 'battle', {'round': int(m[1])}
        title = read('SettlementResultOcr')
        if title in ('模拟完成', '模拟中断'):
            return 'result', {'hints': [title, '主首领和隐藏核心需分别核对']}
        return 'unknown', {'hints': ['未可靠识别卫戍协议画面']}
