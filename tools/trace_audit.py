"""Offline transition checks for N15-001. Never connects to an emulator."""
import argparse
from collections import Counter
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'.runtime/live-steps'
OUTPUT=ROOT/'.runtime/experiments/live-replay'


def records(source=SOURCE):
    rows=[json.loads(line) for line in (source/'log.jsonl').read_text(encoding='utf8').splitlines() if line.strip()]
    start=next(i for i,r in enumerate(rows) if r.get('before')=='1797743610407')
    rows=rows[start:]
    end=next(i for i,r in enumerate(rows) if r.get('frame')=='1797751820088')
    return rows[:end+1]


def observations(rows,source=SOURCE,rescan=False):
    from field_vision import Vision
    from live_vision import scan
    import cv2 as cv
    frames={row['frame']:row['observation'] for row in rows if row.get('observation')}
    ids=sorted({r[f] for r in rows for f in ('frame','before','after') if r.get(f)})
    v=Vision()
    for key in ids:
        if not (source/(key+'.png')).is_file():
            raise ValueError('缺失帧 '+key)
        if rescan or frames.get(key,{}).get('scene','unknown') in ('unknown','result'):
            data=scan(v,cv.imread(str(source/(key+'.png'))))
            data.pop('texts',None)
            frames[key]=data
    return frames


def classify(a,b,gesture):
    """Classify a pair without reading its human log caption."""
    sa,sb=a['scene'],b['scene']
    x,y=gesture[:2]
    swipe=len(gesture)==5
    if sa=='shop':
        if a['ready'] and 1090<x<1270 and 60<y<160 and sb in ('unknown','battle','popup'):return 'ready'
        if sb=='facing' and swipe and b.get('facing'):
            point=b['facing']
            if abs(point['x']-gesture[2])<39 and abs(point['y']-gesture[3])<42:return 'place'
        if sb=='inspect' and not swipe:return 'inspect'
        if sb=='equipment' and not swipe:return 'item-info'
        if sb=='shop' and a['round']==b['round']:
            if swipe:
                if x>1160 and 195<y<270:return 'skill'
                if 374<=y<430:return 'equip'
            elif x>1140 and 414<y<510 and b['gold']==a['gold']-1:return 'refresh'
            elif b.get('confirm') and abs(x-b['confirm']['x'])<27:
                if a['gold']==b['gold']:return 'preview'
            elif a.get('confirm') and abs(x-a['confirm']['x'])<27 and abs(y-a['confirm']['y'])<26:
                if b['gold']<a['gold']:return 'spend'
                if a['gold']==b['gold'] and len(a['cards'])==2 and all(c['cost']==0 for c in a['cards']):
                    return 'reward'
    if sa=='popup' and sb in ('battle','unknown') and x>650 and 385<y<565:return 'confirm-ready'
    if sa=='facing' and sb=='shop':
        if swipe and max(abs(gesture[2]-x),abs(gesture[3]-y))>=96:return 'orient'
        if not swipe and a.get('cancel'):return 'cancel'
    if sa=='inspect' and sb=='inspect' and 320<y<413:return 'skill-info'
    if sa in ('equipment','inspect') and sb=='shop':
        if y<85:return 'return'
        if sa=='inspect' and 235<y<510 and b['gold']>a['gold']:return 'sell'
    if sa in ('bounty','tactics'):
        if sa==sb and b.get('confirm'):return 'choose'
        if sb in ('unknown','shop') and a.get('confirm'):return 'confirm-choice'
    return 'unresolved'


def audit(rows,frames):
    links={r['before']:r['after'] for r in rows if 'after' in r}
    actions=[]
    by_round={}
    errors=[]
    prev=None
    for entry in rows:
        if 'gesture' not in entry:continue
        key=entry['before']
        after=links[key]
        a,b=frames[key],frames[after]
        label=classify(a,b,entry['gesture'])
        if label=='unresolved':
            errors.append(f'{key} {a["scene"]} → {b["scene"]}')
        if label in ('spend','reward'):
            if not prev or prev['action']!='preview':
                errors.append('缺购买预览 '+key)
            else:
                preview=frames[prev['frame']]
                x=entry['gesture'][0]
                card=next((c for c in preview['cards'] if abs(c['x']-x)<28),None)
                if not card and preview.get('upgrade') and abs(preview['upgrade']['x']-x)<28:
                    card={**preview['upgrade'],'name':'升级'}
                if not card or card['cost']!=a['gold']-b['gold']:
                    errors.append('购买金额不匹配 '+key)
        if label=='ready':
            rnd=a['round']
            if rnd in by_round:errors.append('重复开战 '+str(rnd))
            by_round[rnd]={'round':rnd,'frame':key,'hp':a['hp'],'shop':a['shop'],'gold':a['gold'],
                           'slots':a['slots'],'visibleBonds':a.get('visibleBonds')}
        prev={'frame':key,'after':after,'action':label}
        actions.append(prev)
    if list(by_round)!=list(range(1,15)):errors.append('开战顺序不完整')
    last=frames['1797751820088']
    if not (last.get('scene')=='result' and last.get('level')==15 and last.get('round')==14 and
            last.get('confirmed') and last.get('outcome')=='main'):
        errors.append('终局证据不完整')
    counts=Counter(r['action'] for r in actions)
    if len(actions)!=len(links) or counts['place']!=counts['orient']:errors.append('动作前后帧不配对')
    last_bonds=frames['1797751799892'].get('visibleBonds',{})
    return {'mode':'recorded-transition-audit','source':'N15-001','errors':errors,'counts':dict(counts),
            'frames':len(frames),'rounds':list(by_round.values()),'actions':actions,'result':last,
            'visibleBonds':last_bonds,'visibleSum':sum(last_bonds.values())}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--rescan',action='store_true',help='重新识别所有本地帧')
    parser.add_argument('--cache',action='store_true',help='只用上次生成的 OCR 快照')
    args=parser.parse_args()
    rows=records()
    OUTPUT.mkdir(exist_ok=True,parents=True)
    cache=OUTPUT/'cache.json'
    if args.cache and not args.rescan:
        frames=json.loads(cache.read_text(encoding='utf8'))
    else:
        frames=observations(rows,rescan=args.rescan)
        cache.write_text(json.dumps(frames,ensure_ascii=False),encoding='utf8')
    report=audit(rows,frames)
    (OUTPUT/'audit.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    print(len(report['actions']),'gestures',len(report['rounds']),'rounds',report['counts'])
    print('outcome',report['result'].get('outcome'),'visible',report['visibleSum'],'errors',report['errors'])
    raise SystemExit(2 if report['errors'] else 0)
