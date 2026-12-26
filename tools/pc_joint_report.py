"""Summarize PC joint simulation receipts without reading or controlling the game."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from ladder_report import FULL, ROOT, MODES, obj, stats


def summarize(rows):
    first=next((r for r in rows if r.get('decision')=='match attached'),None)
    if not first or obj(first.get('result')).get('mode') not in MODES:
        raise ValueError('未找到联合模拟接管记录')
    by_round={}
    final=None
    current=None
    attached=[]
    identity=tuple(first['result'].get(k) for k in ('mode','band','stage'))
    for row in rows:
        if row.get('decision')=='match attached':
            if tuple(row['result'].get(k) for k in ('mode','band','stage'))!=identity:
                raise ValueError('接管记录的模式、指挥官或地图不同')
            attached.append(row['round'])
        if row.get('decision')=='match end':
            final=obj(row.get('result'))
            break
        n=row.get('round')
        if n is None and row.get('decision')=='stop':
            n=current
        if type(n) is int and first['round']<=n<=15:
            if row.get('decision')=='match attached' and current and current>n:
                raise ValueError('接管顺序与本局回合冲突')
            current=n
            by_round.setdefault(n,[]).append(row)
    rounds=[]
    gaps=[]
    infer=[]
    for n,group in by_round.items():
        tags=Counter(r['decision'] for r in group)
        prep=[r for r in group if r['decision']=='prep']
        sub=[]
        layout_ms=[]
        moves=0
        prev=None
        for row in group:
            if row['decision'] in ('prep start','stop','prep cutoff','match attached','starting battle'):
                prev=None
            if row['decision']!='prep':
                continue
            result=obj(row.get('result'))
            infer.append(row.get('inferMs'))
            ready=obj(result.get('ready')) or result
            if ready.get('startedRound')==n and ready.get('submitted') is True:
                sub.append(row['t'])
            layout=obj(result.get('layout'))
            if layout.get('totalMs') is not None:
                layout_ms.append(layout['totalMs'])
                moves+=len(layout.get('actions',[]))
            if row.get('action') in ('ready','end'):
                prev=None
            else:
                if prev is not None:
                    gaps.append(round(1000*(row['t']-prev),2))
                prev=row['t']
        active=[obj(x.get('result')).get('activePrepMs') for x in group if x['decision']=='starting battle']
        own=obj(obj(prep[-1].get('state')).get('self')) if prep else {}
        layers={b['bondId']:b['layers'] for b in own.get('bonds',[])
                if b.get('active') and type(b.get('layers')) is int and not b.get('layerReadFailed')}
        rounds.append(dict(round=n,life=own.get('lp'),decisions=len(prep),moves=moves,layers=layers,
                           layoutMs=sum(layout_ms) if layout_ms else None,
                           activeMs=active[0] if len(active)==1 else None,
                           ready=len(active)==len(sub)==1 and not tags['ready unverified'],
                           cutoff=bool(tags['prep cutoff']),stops=tags['stop'],
                           clockReady=any(x.get('decisionSource')=='clock' and x.get('action')=='ready' for x in prep),
                           warnings=tags['shop observation warning']))
    return dict(gameMode=first['result']['mode'],commander=first['result'].get('band'),
                startRound=first['round'],attached=attached,rounds=rounds,stops=sum(r['decision']=='stop' for r in rows),
                ready=[r['round'] for r in rounds if r['ready']],
                cutoffs=[r['round'] for r in rounds if r['cutoff']],
                inferMs=stats(infer),actionGapMs=stats(gaps),outcome=(final or {}).get('outcome'),
                passed=(final or {}).get('passedRounds'))


def seconds(value):
    return '—' if value is None else f'{value/1000:.2f}'


def render(summary):
    result={'completed':'模拟完成','interrupted':'模拟中断'}.get(summary['outcome'],'没有结算回执')
    if type(summary['passed']) is int:
        result+=f"，通过 {summary['passed']} 回合"
    timing=summary['inferMs']
    gaps=summary['actionGapMs']
    lines=['# 官服 PC 联合模拟单局复盘','',
           f"从第 {summary['startRound']} 回合整备开始接管。{result}。控制器记录 {summary['stops']} 次停止。",
           "附加到当前局的回合为 "+'、'.join(map(str,summary['attached']))+"。仅统计实际操作本席的记录。",
           '',f"AlphaArk 记录了 {timing['count']} 次整备决策，推理中位数 {timing['median']} 毫秒，P95 为 {timing['p95']} 毫秒。",
           f"同一整备期相邻操作回执间隔中位数 {seconds(gaps['median'])} 秒，P95 为 {seconds(gaps['p95'])} 秒。该间隔不含整轮收尾布阵和就绪。",
           '','| 回合 | 最近生命 | 整备决策 | 收尾调阵步数 | 调阵秒数 | 整备秒数 | 就绪记录 |',
           '| ---: | ---: | ---: | ---: | ---: | ---: | --- |']
    for r in summary['rounds']:
        status='倒计时保护' if r['cutoff'] else ('保留时间就绪' if r['clockReady'] else '已提交') if r['ready'] else '未确认'
        if r['stops']:
            status+=f"，停止 {r['stops']} 次"
        lines.append(f"| {r['round']} | {r['life'] if r['life'] is not None else '—'} | {r['decisions']} | {r['moves']} | {seconds(r['layoutMs'])} | {seconds(r['activeMs'])} | {status} |")
    lines+=['','整备用时采用框架回执，不包括此前的联防、队友同步和服务器等待。倒计时保护表示程序已停止发送本回合后续输入。最近生命取最后一次整备决策前的可见信息。','']
    return '\n'.join(lines)


def read_segments(games,folder):
    rows=[]
    identity=None
    for i,game in enumerate(games):
        if not re.fullmatch(r'game[0-9]+',game) or game in games[:i]:
            raise ValueError('需要互不重复的 gameNN 目录名')
        log=folder/game/'decisions.jsonl'
        segment=[json.loads(s) for s in log.read_bytes().splitlines() if s.endswith(b'}')]
        if not segment or (rows and (rows[-1]['decision']!='stop' or rows[-1]['t']>segment[0]['t'])):
            raise ValueError('只可接续同局内按时间排序的停止片段')
        states=[x['state']['match'] for x in segment if x.get('decision')=='prep' and x.get('state')]
        if not states and (not i or i==len(games)-1 or any(
                x['decision'] not in ('shop observation warning','stop') for x in segment)):
            raise ValueError('缺少可核对的对局状态')
        for state in states:
            key=(state.get('stageId'),state.get('bossId'),tuple(sorted(state.get('disabledBonds') or [])))
            if identity is not None and key!=identity:
                raise ValueError('地图、首领或禁用列表不一致')
            identity=key
        rows.extend(segment)
    return rows


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--game',nargs='+',required=True)
    games=cli.parse_args().game
    rows=read_segments(games,ROOT/FULL/'logs/live/alpha-ark')
    result=summarize(rows)
    result['segments']=games
    out=ROOT/'runs/ladder/pc'/games[0]
    out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (out/'report.md').write_text(render(result),encoding='utf8')
    print(render(result))
