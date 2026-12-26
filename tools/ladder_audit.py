"""Check one complete, newly started Strong solo session. Never touches MuMu."""
import argparse
from collections import Counter
import json

from n17_resources import METRICS, STRONG, read_rows
from n17_report import build
from ladder_report import obj, stats


def _manual(row):
    if row.get('mode') != 'auto' or row.get('decisionSource') == 'manual':
        return True
    receipt = obj(row.get('result'))
    return (row.get('manual') is True or receipt.get('manual') is True
            or (row['decision']=='prep recovery' and
                (receipt.get('source')=='manual' or receipt.get('reason')=='manual')))


def _applied(row):
    """Check the final command and receipt after clock/placement overrides."""
    pred = row['strong']
    action = obj(pred.get('action'))
    cmd = obj(row.get('command'))
    result = row.get('result')
    if not action.get('t') or not cmd or not result or _manual(row):
        return False
    receipt = obj(result)
    if (receipt.get('submitted') is False or receipt.get('clicked') is False
            or receipt.get('alreadyTracked') or receipt.get('skipped')):
        return False
    # StrongBackend.decode removes g. and adds derived fields (e.g. frozen).
    name = 'level' if action['t']=='g.levelUp' else action['t'].removeprefix('g.')
    if cmd.get('name') != name:
        return False
    return all(cmd.get(k, True if k=='ready' else None)==v
               for k,v in action.items() if k!='t')


def court_counts(events, branch):
    """Count logged decisions, not unique plan selections or policy evaluations."""
    stages, plans, edits, applied = Counter(), Counter(), Counter(), Counter()
    selected_rounds, changed_rounds, digests = set(), set(), set()
    first_score = None
    timings = []
    for row in events:
        info = obj(obj(row.get('strong')).get(branch))
        if not info:
            continue
        if info.get('sha256'):
            digests.add(info['sha256'])
        if isinstance(info.get('ms'),(int,float)):
            timings.append(info['ms'])
        # A selected or declined plan can be repeated on later actions.
        # Only the first decision with a score identifies a network evaluation.
        if first_score is None and info.get('scores'):
            first_score = dict(round=row.get('round'),target=info.get('target'),
                               scores=info['scores'],stage=info.get('stage'))
        stage = info.get('stage') or 'unknown'
        stages[stage] += 1
        if stage != 'selected':
            continue
        plan = info.get('plan') or 'unknown'
        plans[plan] += 1
        rnd = row.get('round')
        if type(rnd) is int:
            selected_rounds.add(rnd)
        if info.get('changed') is not True:
            continue
        edits[plan] += 1
        if type(rnd) is int:
            changed_rounds.add(rnd)
        if _applied(row):
            applied[plan] += 1
    return dict(calls=sum(stages.values()), stages=dict(stages),sha256=sorted(digests),timingMs=stats(timings),
                firstScore=first_score,
                selected=sum(plans.values()), selectedRounds=sorted(selected_rounds), plans=dict(plans),
                changed=sum(edits.values()), changedRounds=sorted(changed_rounds), changedByPlan=dict(edits),
                applied=sum(applied.values()), appliedByPlan=dict(applied))


def verdict(events, level, screen, workers, elapsed):
    """Completion and the timed rehearsal are independent verdicts."""
    problems = []
    starts = [r for r in events if r['decision']=='match start']
    ends = [r for r in events if r['decision']=='match end']
    if (len(starts)!=1 or starts[0] is not events[0] or
            starts[0].get('action',{}).get('mode') != f'mode_single_{level}'):
        problems.append('缺少唯一的指定规程开局记录')
    if len(workers)!=1:
        problems.append('未能确认单一控制进程')
    breaks = [r['decision'] for r in events if r['decision'] in
              {'stop','restart','resume','resumed','pause','paused','interrupted action','match attached',
               'manual recovery','manual takeover','prep cutoff','ready unverified'} or _manual(r)]
    if breaks:
        problems.append('存在中断、人工接管或未确认的就绪')
    ready = [r['round'] for r in events if r['decision']=='starting battle']
    end = (ends[0].get('result') or {}) if len(ends)==1 else {}
    passed = end.get('passedRounds')
    verified = (len(ends)==1 and ends[0] is events[-1] and screen.get('confirmed')
                and screen.get('scene')=='result' and screen.get('level')==level
                and type(passed) is int and screen.get('round')==passed)
    loss = verified and end.get('outcome')=='interrupted' and screen.get('outcome')=='loss' and 0<=passed<14
    if loss:
        problems.append(f'第 {passed+1} 回合战败')
    elif not (verified and end.get('outcome')=='completed' and passed in (14,15)
              and screen.get('outcome')==('hidden' if passed==15 else 'main')):
        problems.append('客户端截图与框架未共同确认通关')
    expected = (passed+1,) if loss else (15,) if passed==15 else (14,15)
    if len(ready) not in expected or ready!=list(range(1,len(ready)+1)):
        problems.append('就绪回执缺失或重复')
    timed = [r for r in elapsed if r.get('elapsedMs') is not None and r.get('budgetMs')]
    over = [r['round'] for r in timed if max(r['elapsedMs'],r['activeMs'] or 0)>r['budgetMs']]
    recoveries = [r for r in events if r['decision']=='prep recovery']
    guards = Counter(r['placementGuard'] for r in events if r.get('placementGuard'))
    commander=obj(starts[0].get('action')).get('band') if len(starts)==1 else None
    return dict(unattendedClear=not problems,issues=problems,ready=ready,workerCount=len(workers),
                commander=commander,courtOpeningMatched=commander=='band_bonus',
                rehearsalWithinBudget=bool(ready) and [r['round'] for r in timed]==ready and not over,
                overBudget=over,timedRounds=len(timed),stops=breaks,
                court9=court_counts(events,'court9'), court10=court_counts(events,'court10'),
                placementGuardCount=sum(guards.values()), placementGuard=dict(guards),
                prepRecoveryCount=len(recoveries), autoPrepRecoveryCount=sum(not _manual(r) for r in recoveries),
                recoveries=dict(Counter(obj(r.get('result')).get('reason') or 'unknown' for r in recoveries)))


def verify_frame(directory):
    # Re-read the archived terminal image using an independent OCR pipeline.
    import cv2
    import numpy as np
    from field_vision import Vision
    from live_vision import scan
    frames=list(directory.glob('match-end-*.png'))
    if len(frames)!=1:
        return {}
    img=cv2.imdecode(np.fromfile(frames[0],dtype=np.uint8),cv2.IMREAD_COLOR)
    if img is None or img.shape!=(720,1280,3):
        return {}
    z=scan(Vision(),img)
    return {k:z.get(k) for k in ('scene','level','round','confirmed','outcome')}


def audit(game, level):
    d,r,e=build(game,0)
    folder=METRICS/game
    src=STRONG/game
    rows=list(read_rows(src/'decisions.jsonl'))
    workers=set()
    sample_times=[]
    for file in folder.glob('counters-*.jsonl'):
        for item in read_rows(file):
            stamp=item['time']/1000
            if rows[0]['t']<=stamp<=rows[-1]['t']:
                for p in item['processes']:
                    if p['kind']=='worker':
                        workers.add(p['id'])
                        sample_times.append(stamp)
    screen=verify_frame(src)
    checks=verdict(rows,level,screen,workers,e)
    timeline=[rows[0]['t'],*sorted(sample_times),rows[-1]['t']]
    checks['maxCounterGapSec']=round(max(b-a for a,b in zip(timeline,timeline[1:])),2)
    if checks['maxCounterGapSec']>10:
        checks['issues'].append('控制进程采样间断超过 10 秒，无法确认连续性')
        checks['unattendedClear']=False
    checks.update(game=game,level=level,screen=screen,durationSec=round(rows[-1]['t']-rows[0]['t'],1))
    warnings=[x for x in rows if x['decision']=='shop observation warning']
    checks['shopWarnings']=len(warnings)
    checks['shopWarningRounds']=sorted({x['round'] for x in warnings if x.get('round')})
    checks['sceneBranchSkips']=sum(x['result'].get('performance',{}).get('sceneBranchSkips',0)
                                   for x in rows if x['decision']=='starting battle')
    for name, tag in [('openingScanMs','prep start'),('refreshMs','holdings refresh')]:
        checks[name]=stats(x['result'].get('scanMs') for x in rows if x['decision']==tag)
    checks['cpuMean']={k:r[k].get('automation',{}).get('cpuMachinePercent',{}).get('mean')
                       for k in ('active','prep','battle')}
    (folder/'acceptance.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return checks


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game',required=True)
    parser.add_argument('--level',required=True,type=int,choices=range(16,21))
    opts=parser.parse_args()
    checks=audit(opts.game,opts.level)
    print(json.dumps(checks,ensure_ascii=False))
    raise SystemExit(0 if checks['unattendedClear'] else 1)
