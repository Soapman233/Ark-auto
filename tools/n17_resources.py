"""Aggregate passive performance counters over completed in-game intervals."""
from pathlib import Path
import argparse
import json
import re
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
STRONG = ROOT / '.runtime/ark-full/ArkHarness/logs/live/strong'
METRICS = ROOT / 'runs/ladder/n17-lean'
APP = ('worker', 'sidecar', 'launcher', 'driver')


def read_rows(file, offset=0):
    with file.open('rb') as stream:
        stream.seek(offset)
        for raw in stream:
            if raw.endswith(b'\n') and raw.strip():
                yield json.loads(raw)


def phases(events, comparable):
    windows = []
    waiting = None
    final = None
    for row in events:
        kind = row.get('decision')
        t = row.get('t')
        if not t:
            continue
        if kind in ('stop','reconnect','prep cutoff','ready unverified'):
            waiting = None
        if kind == 'waiting for battle result':
            waiting = (row.get('round'), t)
        if (kind == 'boss timing' and waiting and waiting[0] == row.get('round') == 15
                and (row.get('result') or {}).get('phase') == 'end'):
            if 15 in comparable and t-2 > waiting[1]+2:
                windows.append((waiting[1]+2,t-2,'battle',15))
            waiting = None
        if kind == 'starting battle':
            rnd = row.get('round')
            length = row.get('result',{}).get('activePrepMs')
            if not length:
                waiting = None
                continue
            # The game acknowledges ready slightly later than the clock stops.
            # Only include samples wholly inside a phase, leaving margins.
            start = t-length/1000
            if rnd in comparable:
                if (waiting and waiting[0] in comparable and waiting[0] == rnd-1
                        and start-3 > waiting[1]+2):
                    windows.append((waiting[1]+2,start-3,'battle',waiting[0]))
                windows.append((start+1,t-2,'prep',rnd))
            waiting = None
        if kind == 'match end':
            if waiting and waiting[0] in comparable and t-5 > waiting[1]+2:
                windows.append((waiting[1]+2,t-5,'battle',waiting[0]))
            final = t
            break
    return windows, final


def weighted(rows, name):
    items = [(dt, val[name]) for dt,val in rows if val.get(name) is not None]
    if not items:
        return None
    total = sum(d for d,v in items)
    acc = 0
    for weight, value in sorted(items, key=lambda pair: pair[1]):
        acc += weight
        if acc >= .95*total:
            break
    return dict(n=len(items),mean=round(sum(d*v for d,v in items)/total,2),
                p95=round(value,2),peak=round(max(v for d,v in items),2))


def series(windows, counters, logical):
    for before, after in zip(counters, counters[1:]):
        dt = after['elapsed'] - before['elapsed']
        begin, end = before['time']/1000, after['time']/1000
        if not 0 < dt <= 5 or abs(end-begin-dt) > .5:
            continue
        target = next(((phase,rnd) for a,b,phase,rnd in windows if begin >= a and end <= b),None)
        if not target:
            target = ('other', None)
        prior = {p['kind']:p for p in before['processes']}
        current = {p['kind']:p for p in after['processes']}
        metrics = {}
        for k,p in current.items():
            if k not in prior or prior[k]['id'] != p['id']:
                continue
            diff = p['cpuSeconds']-prior[k]['cpuSeconds']
            if diff < 0:
                continue
            metrics[k] = dict(cpu=100*diff/logical/dt,ram=p['ramMiB'],
                              gpu3D=p.get('gpu3D'),vram=p.get('dedicatedMiB'))
        members = APP + (('court',) if 'court' in prior or 'court' in current else ())
        if all(k in metrics for k in members):
            metrics['automation']={name:sum(metrics[k][name] for k in members) for name in ('cpu','ram')}
            if 'vm' in metrics:
                metrics['combined']={name:metrics['automation'][name]+metrics['vm'][name]
                                     for name in ('cpu','ram')}
        if 'vm' in metrics and 'worker' in metrics:
            yield (*target,dt,metrics)


def summarize(intervals):
    out = {}
    for group in ('vm','automation','combined','worker','sidecar','driver','launcher','court'):
        rows = [(dt,m[group]) for phase,rnd,dt,m in intervals if group in m]
        if not rows:
            continue
        out[group]=dict(seconds=round(sum(d for d,v in rows),2),cpuMachinePercent=weighted(rows,'cpu'),
                        workingSetMiB=weighted(rows,'ram'),gpu3DPercent=weighted(rows,'gpu3D'),
                        dedicatedMiB=weighted(rows,'vram'))
    return out


def report(game, decisions):
    if not re.fullmatch('game[0-9]+',game) or decisions['game'] != game:
        raise ValueError('game mismatch')
    windows,final = phases(read_rows(STRONG/game/'decisions.jsonl',decisions['offset']),
                           decisions['summary']['comparableRounds'])
    entries=[]
    for meta in sorted((METRICS/game).glob('start-*.json')):
        settings=json.loads(meta.read_text(encoding='utf-8-sig'))
        counter=meta.with_name('counters-'+str(settings['start'])+'.jsonl')
        if not counter.exists():
            continue
        entries.extend(series(windows,list(read_rows(counter)),settings['logical']))
    segments=[e for e in entries if e[0] != 'other']
    per_round=defaultdict(list)
    for item in segments:
        per_round[item[1]].append(item)
    return dict(game=game,settled=bool(final or decisions.get('settlementEvidence')),intervals=len(entries),
                sampledRounds=sorted(per_round), active=summarize(entries), all=summarize(segments),
                prep=summarize([x for x in entries if x[0]=='prep']),
                battle=summarize([x for x in entries if x[0]=='battle']),
                byRound={r:summarize(rows) for r,rows in per_round.items()})


if __name__ == '__main__':
    from n17_decisions import analyze
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game',required=True)
    parser.add_argument('--offset',type=int,required=True)
    args=parser.parse_args()
    stats=report(args.game,analyze(args.game,args.offset))
    print(json.dumps(stats,allow_nan=False))
