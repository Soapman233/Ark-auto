"""Optional changes to equal-price buying preferences. No direct input or forced sales."""
from pathlib import Path
import json


class Pivot:
    def __init__(self, styles):
        self.styles = [s for s in styles if s['status'] == 'rules']
        self.last_round = 0
        self.previous = None
        self.applied = None

    def consider(self, current, visible, chess, bonds, inactive=(), seconds=None):
        """Sample one stable, public snapshot per round. Commit at most once."""
        if self.applied:
            return
        rnd = visible['match'].get('round')
        if type(rnd) is not int or not 3 <= rnd <= 10 or rnd <= self.last_round:
            return
        own = visible['self']
        if seconds is not None and seconds < 32:
            return
        if type(own.get('lp')) is not int or own['lp'] < 9 or own.get('offers'):
            return
        disabled = visible['match'].get('disabledBonds')
        if not isinstance(disabled, list) or not isinstance(own.get('bonds'), list):
            return
        names = {chess.get(p.get('id'), {}).get('name')
                 for area in ('board', 'hand') for p in own.get(area, [])
                 if p and p.get('kind') == 'chess'}
        names.discard(None)
        layers = {b['bondId']: b['layers'] for b in own['bonds'] if b.get('active')
                  and type(b.get('layers')) is int}
        prior = self.previous if self.last_round == rnd-1 else None
        self.previous = None
        self.last_round = rnd
        # Preserve an established line; only pivot from an underdeveloped one.
        baseline = len(names.intersection(current['core']))
        if baseline >= 2 or layers.get(current['main'], 0) >= 120:
            return
        candidates = []
        for style in self.styles:
            key = style['main']
            if key in inactive or key in disabled and bonds.get(key, {}).get('isCore'):
                continue
            held = sorted(names.intersection(style['core']))
            if len(held) < max(2,baseline+1) or layers.get(key,0) < 20:
                continue
            score = (len(held), min(layers[key], 500), style.get('commander') == own.get('bandId'))
            candidates.append((score,style,held))
        if not candidates:
            return
        _, leader, held = max(candidates, key=lambda c:c[0])
        self.previous = leader['id']
        if prior != self.previous:
            return
        self.applied = dict(round=rnd, start=current['id'], target=leader['id'], held=held,
                            layers=layers[leader['main']])
        return leader


def replay():
    root = Path(__file__).resolve().parents[1]
    kit = root/'.runtime/ark-full/ArkHarness'
    styles = json.loads((root/'client/data/styles.json').read_text('utf8'))
    raw = json.loads((kit/'data/catalog-newsim.json').read_text('utf8'))['raw']
    rows = []
    for path in sorted((kit/'logs/live').glob('*/game*/decisions.jsonl')):
        states = [x['state'] for line in path.read_text('utf8').splitlines()
                  if (x:=json.loads(line)).get('decision')=='prep' and x.get('state')]
        if not states: continue
        first = states[0]
        mode = first['config']['modeId']
        static = json.loads((root/'client/data/pool.json').read_text('utf8'))['modes'].get(mode,[])
        start = next(s for s in styles if s['id']=='court')
        test = Pivot(styles)
        for st in states:
            test.consider(start, st, raw['chess'], raw['bonds'], static)
        rows.append({'source':path.parent.relative_to(kit/'logs/live').as_posix(),
                     'mode':mode, 'decisions':len(states), 'pivot':test.applied})
    out = root/'runs/desktop-lab/pivot'
    out.mkdir(parents=True,exist_ok=True)
    report = {'sessions':len(rows),'withAdvice':sum(r['pivot'] is not None for r in rows),
              'startStyle':'court','method':'observation-only; no counterfactual rollouts or live input',
              'records':rows}
    (out/'replay.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),'utf8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':
    replay()
