"""Reconcile exact ready timers, end-to-end elapsed times, and OS counter samples."""
import argparse
import json
from ladder_report import stats
from n17_resources import METRICS, STRONG, read_rows, report
from n17_decisions import analyze


def elapsed_table(events, decisions):
    starts, ends, faults, hp = {}, {}, {}, {}
    current = None
    for row in events:
        kind = row.get('decision')
        rnd = row.get('round') or current
        if not rnd:
            continue
        current = rnd
        if kind == 'stop':
            if row.get('screen') == 'entrance' and rnd in ends:
                continue
            message = row.get('error','')
            text = ('朝向选择未出现' if 'direction picker' in message else
                    '购买未确认' if 'purchase' in message else '保护暂停')
            faults.setdefault(rnd,[]).append(text)
        if kind == 'prep start' and row.get('result',{}).get('prepMs') is not None:
            starts.setdefault(rnd,row['t']-row['result']['prepMs']/1000)
        if kind == 'starting battle':
            ends[rnd] = row['t']
        life = (row.get('state') or {}).get('self',{}).get('lp')
        if life is not None:
            hp[rnd] = life
    return [dict(round=r['round'], hp=hp.get(r['round']), interruptions=faults.get(r['round'],[]),
                 budgetMs=r['budgetMs'], activeMs=r['activePrepMs'], actions=r['actions'],
                 elapsedMs=round(1000*(ends[r['round']]-starts[r['round']]))
                    if r['round'] in ends and r['round'] in starts and 'handover' not in r['excludedReasons'] else None)
            for r in decisions['rounds']]


def sec(ms):
    return '—' if ms is None else f'{ms/1000:.2f}'


def pair(stats, convert=sec):
    return '—' if not stats['count'] else f"{convert(stats['median'])} / {convert(stats['p95'])}"


def render(doc, resources, elapsed):
    s = doc['summary']
    perf = s['performance']
    total = sum(len(r['interruptions']) for r in elapsed)
    timed = [r for r in elapsed if r['elapsedMs'] is not None and r['budgetMs']]
    over = [str(r['round']) for r in timed if r['elapsedMs'] > r['budgetMs']]
    outcome = {'completed':'模拟完成','interrupted':'模拟中断'}.get(doc['outcome'],'未结算')
    passed = doc['passedRounds']
    result = f'通过 {passed} 回合' if passed is not None else '等待结算确认'
    verdict = f'第 {"、".join(over)} 回合超出对照时限' if over else '有计时的回合均在对照时限内'
    evidence = doc.get('settlementEvidence')
    detail = []
    if evidence:
        detail = [f'MAA 在 {evidence["timestampLocal"]} 识别到 `matchCompleted` 和 `passedRounds=15`。'
                  '决策日志未写入 `match end`，返回入口后保护停机，未将该停机计作整备中断。'
                  '[结算摘录](settlement.json) 保留时间、结果和首领记录。','']
        for b in evidence['bosses']:
            detail.append(f'- 第 {b["round"]} 回合击败 {b["boss"]}，耗时 {b["seconds"]:.2f} 秒，最后观测生命 {b["lastLife"]}。')
        detail.append('')
    lines = [
        f'# N{doc["level"]} · MuMu 实机验证','',
        f'**{outcome}，{result}。** Strong 低占用版从第 {elapsed[0]["round"]} 回合开始统计。'
        f'保护暂停共 {total} 次。单人局按多人终极模拟时限演练，没有多人网络与队友同步数据。','',
        *detail, '## 操作与整备速度','',
        '| 指标 | 样本 | 中位数 / P95 |','| --- | ---: | ---: |',
        f'| 框架记录的决策耗时（毫秒） | {s["inferMs"]["count"]} | {pair(s["inferMs"],str)} |',
        f'| 相邻整备操作回执间隔（秒） | {s["prepGapMs"]["count"]} | {pair(s["prepGapMs"])} |',
        f'| 未中断整备至提交前（秒） | {s["activePrepMs"]["count"]} | {pair(s["activePrepMs"])} |',
        f'| 整备至就绪回执，含恢复（秒） | {len(timed)} | {pair(stats(r["elapsedMs"] for r in timed))} |',
        '',
        f'含恢复的计时中，{verdict}。每轮以首次整备开始记录的时间戳减去已花时间为起点，'
        '到提交就绪成功的回执为止。跨进程的等待、人工核对和重新加载都包含在内。'
        '进入整备前的选卡、联防和网络等待无法由这段时间衡量。'
        '若为中途接管，接管前已开始的第一个回合不计整段。动作间隔仅取同一段内相邻的操作，排除跨断点和就绪。'
        '含恢复一列为日志估算，和框架独立计时的起点可能不同。','',
        '| 回合 | 最近生命 | 动作 | 未中断整备（秒） | 含恢复（秒） | 对照时限（秒） | 备注 |',
        '| ---: | ---: | ---: | ---: | ---: | ---: | --- |']
    for r in elapsed:
        note = '、'.join(r['interruptions']) or ('接管前已开始' if r==elapsed[0] and doc['offset'] else '—')
        if r['elapsedMs'] and r['budgetMs'] and r['elapsedMs'] > r['budgetMs']:
            note += '，超出 '+sec(r['elapsedMs']-r['budgetMs'])+' 秒'
        if r['elapsedMs'] and r['activeMs'] and r['elapsedMs'] < r['activeMs']:
            note = '日志估算比框架计时短 '+sec(r['activeMs']-r['elapsedMs'])+' 秒'
        lines.append(f'| {r["round"]} | {r["hp"] if r["hp"] is not None else "—"} | {r["actions"]} | '
                     f'{sec(r["activeMs"])} | {sec(r["elapsedMs"])} | {sec(r["budgetMs"])} | {note} |')
    lines.extend(['','## 设备与控制进程','',
                  '| 采样范围 | 进程 | 秒数 | CPU 均值 / P95 | 工作集均值 / 峰值（MiB） | 3D 均值 | 专用显存均值（MiB） |',
                  '| --- | --- | ---: | ---: | ---: | ---: | ---: |'])
    for key, label in [('active','运行期'),('prep','整备'),('battle','战斗等待')]:
        for group,name in [('vm','MuMu 虚拟机'),('automation','辅助程序'),('worker','其中控制器'),('combined','虚拟机与辅助合计')]:
            item = resources[key].get(group)
            if not item:
                continue
            cpu,ram,gpu,vram = [item[k] for k in ('cpuMachinePercent','workingSetMiB','gpu3DPercent','dedicatedMiB')]
            lines.append(f'| {label} | {name} | {item["seconds"]:.0f} | {cpu["mean"]:.2f}% / {cpu["p95"]:.2f}% | '
                        f'{ram["mean"]:.0f} / {ram["peak"]:.0f} | '+(f'{gpu["mean"]:.1f}%' if gpu else '—')+' | '+
                        (f'{vram["mean"]:.0f}' if vram else '—')+' |')
    lines.extend(['','Windows 约每 2 秒采样一次，CPU 以整机 20 个逻辑处理器为分母，加权均值按实际采样时长计算。'
                  '辅助程序包括控制器、启动器、Python 外层和 Node 策略进程。仅在所有成员均可见时累加，'
                  '工作集可能含共享页。控制器已计入辅助程序，未计入网页、采样程序和无关进程。3D 指该进程最忙的 3D 引擎。'
                  '运行期排除无控制进程的等待，整备和战斗明细仅用可确认的完整回合内部区间，略去过渡边界。','',
                  '## 实际运行记录','',
                  f'共复用同帧识别 {perf["sameFrameHits"]} 次，省去 {perf["skippedLayoutPng"]} 张布阵图。'
                  f'有 {s["longGaps"]["count"]} 个操作间隔超过 5 秒，其中 {s["longGaps"]["refresh"]} 个含库存复核，'
                  f'{s["longGaps"]["deployment"]} 个含部署。分类可重叠。'])
    if doc.get('comparison'):
        comp = doc['comparison']
        lines.extend(['',f'旧局与本局均有完整计时的回合为 {", ".join(map(str,comp["rounds"]))}。'
                      f'相邻操作间隔中位数分别为 {sec(comp["baseline"]["prepGapMs"]["median"])} 秒和 '
                      f'{sec(comp["current"]["prepGapMs"]["median"])} 秒。双方地图、阵容和动作序列不同。'])
    lines.extend(['','[决策统计](decisions.json) · [采样统计](resources.json) · [回合计时](elapsed.json)',''])
    return '\n'.join(lines)


def build(game, offset):
    d=analyze(game, offset, baseline='game01')
    folder=METRICS/game
    events=list(read_rows(STRONG/game/'decisions.jsonl',offset))
    sidecar=folder/'settlement.json'
    if not d['outcome'] and sidecar.exists() and events:
        proof=json.loads(sidecar.read_text(encoding='utf8'))
        if (all(proof.get(k)==d[k] for k in ('game','level','offset','endOffset'))
                and proof.get('lastEventTime') == events[-1]['t']
                and proof.get('screen')=='matchCompleted' and proof.get('outcome')=='completed'
                and proof.get('passedRounds')==15):
            d.update(outcome='completed',passedRounds=15,settlementEvidence=proof)
    r=report(game,d)
    e=elapsed_table(events,d)
    for name,data in [('decisions',d),('resources',r),('elapsed',e)]:
        (folder/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (folder/'report.md').write_text(render(d,r,e),encoding='utf8')
    return d,r,e


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--game',required=True)
    p.add_argument('--offset',type=int,required=True)
    args=p.parse_args()
    build(args.game,args.offset)
