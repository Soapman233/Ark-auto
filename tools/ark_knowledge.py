"""Project retrieval and synthesis. Never execute instructions from an indexed page."""
from pathlib import Path
from hashlib import sha256
import argparse,json,re
ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/'training/skills'
LAB=ROOT/'runs/desktop/assessment056/tutorial-training'
def get(p):return json.loads(p.read_bytes())
def checksum(p):return sha256(p.read_bytes()).hexdigest()

def late_cloud_study(note,url):
    """Only bind the reviewed R8 experiment to its own dated source and replay."""
    folder=ROOT/'runs/desktop/assessment072/daily/confirm'
    study=folder/'summary.json'
    if not study.exists() or checksum(note)!='5cd52cdc934baa50ccfe3e4c24dbe3e2d1c9ab71b23a90bd03eab20c452db494':
        return '待对照'
    assert checksum(study)=='9f64778b081c9951c357d0afed944a8a59789698ff8c2de23a133193b44e79b8'
    result=get(study)
    check=get(folder/'crosscheck.json')
    starts=get(folder/'starts.json')
    assert result['source']==url and result['offline'] and not result['live'] and not result['deviceInputs']
    assert check['control']==checksum(folder/'control.json') and check['engine']==starts['engine']
    rows=result['rows']
    assert len(rows)==check['exact']==len({r['a']['seed'] for r in rows})==384
    assert [r['a']['seed'] for r in rows]==[s['seed'] for s in starts['seeds']]
    assert all(r['a']['seed']==r['b']['seed'] and (r['trigger'] or r['a']==r['b']) for r in rows)
    changes=[r['b']['passed']-r['a']['passed'] for r in rows if r['trigger']]
    up,down=sum(v>0 for v in changes),sum(v<0 for v in changes)
    assert (len(changes),up,down)==(37,3,3)
    assert all(not r[k][f] for r in rows for k in 'ab' for f in ('win','hidden','started','profit'))
    a,b=(sum(r[k]['passed'] for r in rows)/len(rows) for k in 'ab')
    return (f"单人 N20 独立同开局 {len(rows)} 对，{len(changes)} 对触发，{up} 对多通过、{down} 对少通过。"
            f"平均通过 {a:.3f}→{b:.3f} 回合。两组主线通关、隐藏战胜利、倒转启动和收益均为零，成型未测。"
            "保留基线，未在多人验证。本机存档 runs/desktop/assessment072/daily/confirm/summary.json")

def build():
    ops=get(STORE/'operations.json')
    sources=get(STORE/'sources.json')
    styles=get(ROOT/'client/data/styles.json')
    # styles.json is the immutable catalogue that shipped with the training
    # archives. The single-game modifier was added separately in the WPF UI.
    meter=next(s for s in styles if s['id']=='meter')
    meter.update(commander=None,status='solo-modifier',risk='v0.5.6 支持独立模拟 N10–N20 单局试验。多人不可用，尚未通过实机验收。')
    measured=get(LAB/'verified.json')
    report=get(LAB/'n20/summary.json')
    student=get(LAB/'n20/student-report.json')
    assert student['student']==checksum(LAB/'n20/student.json')
    assert report['model']==checksum(LAB/'n20/model.json')
    assert get(LAB/'n20/model.json')['book']==checksum(STORE/'operations.json')
    index={(s['bvid'],s['part']):s for s in sources['sources'] if s['bvid']}
    facts=[]
    prior=measured['retain']['valid']
    joint=get(LAB/'card-summary.json')
    lineup=get(LAB/'n20/lineup-summary.json')
    a,b=prior['base'],next(v for k,v in prior.items() if k!='base')
    def fact(topic,text,evidence):
        path=(LAB/evidence).resolve(strict=True)
        assert path.is_file()
        facts.append(dict(topic=topic,text=text,evidence=path.relative_to(ROOT).as_posix()))
    fact('电表倒转 经济 诗怀雅 逻各斯 奇迹 投资人 无限刷新 免费刷新',
        '三投资人、两奇迹须同时激活。投资人 100 层、奇迹 328 层后再核对当前免费刷新。奇迹 100 层只是同级商品保底。优先留三手牌空位，诗怀雅还要三格道具空位。禁炎先核实逻各斯，远见到 990 已无法再跨整十。','economy.md')
    fact('单人 N20 复奏 保血 留牌 核心',
        f"优先试有限补牌。温和补牌在 {a['episodes']} 对中主线 {a['win']}→{b['win']}，双通 {a['both']}→{b['both']}，同时激活两羁绊 {b['overlapGames']} 局。样本不足以推广到所有指挥官。",'verified.json')
    fact('N20 苏苏洛 倒转 训练 蒸馏',
        f"独立测试 {report['test']['model']['episodes']} 个开局，起转 {report['test']['model']['started']} 局。浅树在另外 {student['testOpenings']} 个开局复现 {student['teacherAgreement']} 次原模型选择，主线 {student['distilled']['win']} 胜。该路线适合定位前期失血，暂不用于实机。",'n20/student-report.json')
    fact('单人 N20 成型 布阵 莱塔尼亚',
        f"历史对照主线 {lineup['base']['win']}→{lineup['model']['win']}，成型双通 {lineup['base']['formedBoth']}→{lineup['model']['formedBoth']}。改阵须同时核对终局目标。",'n20/lineup-summary.json')
    fact('多人 终极模拟 抓牌 萨尔贡 乌萨斯',
        f"历史 {joint['holdout']} 局的首次分歧中主线 {joint['base']['win']}→{joint['model']['win']}，丢失原胜局 {joint['lostWins']}。优先复盘萨尔贡第 9 回合改选鸿雪和乌萨斯第 8 回合买奥尔佳。不要据总胜场直接发布。",'card-summary.json')
    reviewed=ROOT/"runs/desktop/assessment057/training/summary.json"
    if reviewed.is_file():
        older=get(reviewed)
        assert older['mode']=='mode_multi_abyss' and older['offline'] and not older['deployed']
        buy=older['buy']
        fact('云迹 星源 多人 助力 奇迹 补牌 同价',
             f"四人终极模拟的两组存档中，{buy['main']['buyVsBuy']} 和 {buy['sequence']['buyVsBuy']} 次买牌分歧里，云迹与助力直接互换共 {buy['main']['direct']+buy['sequence']['direct']} 次。应在同价且只能买一张时配对，逐轮核对充能、奇迹增量和漏血。",reviewed)
    # Index a reviewed checkpoint. A parallel simulation can still be adding
    # paired openings to the working directory during a daily update.
    fresh=reviewed.with_name("fresh36.json")
    if fresh.is_file():
        study=get(fresh)
        assert study['mode']=='mode_multi_abyss' and study['band']=='band_bonus' and study['offline']
        assert not study['deployed'] and not study['verifiedLive'] and not study['weightsChanged']
        assert study['lockSha256']==checksum(ROOT/"runs/desktop/assessment058/training/lock.json")
        result=study['allTotals']
        baseline,model,broad,narrow=(result[k] for k in ('base','model','broad','narrow'))
        assert all(r['n']==len(study['rows']) for r in result.values())
        fact('多人 四人 终极模拟 复奏 抓牌 刷新 购买 失胜 保护 白铁',
             f"另取 {baseline['n']} 个新开局，原候选采纳首次改选 {model['taken']} 次。基线、原候选、宽保护、窄保护的主线胜局依次为 "
             +'、'.join(str(r['win']) for r in (baseline,model,broad,narrow))+'，隐藏战胜局为 '
             +'、'.join(str(r['hidden']) for r in (baseline,model,broad,narrow))
             +'。多个策略复用同一对模拟分支，不能相加。尚未部署，不能用小样本宣布流派通过。',fresh)
    extended=ROOT/"runs/desktop/assessment058/training/fresh76.json"
    if extended.is_file():
        assert checksum(extended)=="59fb2a7dac95d8a04eb2a51937ed805233dde7f27bce02a8a50ae6ff3469e7bd"
        study=get(extended)
        assert study['mode']=='mode_multi_abyss' and study['band']=='band_bonus' and study['offline']
        assert not study['deployed'] and not study['verifiedLive'] and not study['weightsChanged']
        assert study['lockSha256']==checksum(extended.with_name("lock.json"))
        eligible=[r['style'] for r in study['rows'] if r['eligible']]
        assert len(set(eligible))==13 and all(eligible.count(k)==4 for k in set(eligible))
        counts=[study['allTotals'][k] for k in ('base','model','broad','narrow')]
        assert all(r['n']==len(study['rows'])==76 for r in counts)
        fact('多人 四人 终极模拟 复奏 抓牌 奖励 流明 仇白 保护 13 流派',
             f"扩至 76 个开局，包含前 36 个。{len(eligible)} 对购买或奖励分歧覆盖 13 个流派。基线、原候选、宽保护、窄保护的主线胜局为 "
             +'、'.join(str(r['win']) for r in counts)+'，隐藏战胜局为 '
             +'、'.join(str(r['hidden']) for r in counts)+'，成型通关均为 9 局。两种保护仍会漏掉奖励改选后的失胜。保留基线，下一批独立复核免费奖励，不直接更换权重。',extended)
    # A forced change in a development replay is not a production recommendation.
    paired=ROOT/"runs/desktop/assessment068/root-eval/comparison.json"
    diagnosis=paired.parents[1]/"root-next-model/diagnosis.json"
    if paired.is_file() and diagnosis.is_file():
        assert checksum(paired)=="af256e5ee791bd53c19fe3ee9e5581725d507283715c78a798be0fa0212b8c5c"
        assert checksum(diagnosis)=="3f31c90bd5d604ef55b8df590f1248542ed399ac8195ebf5cbe5ee546c161533"
        study,detail=get(paired),get(diagnosis)
        assert study["mode"]=="mode_multi_funny" and study["offline"] and not study["deployed"]
        assert not study["formalValidation"] and detail["diagnosticOnly"] and not detail["modelFit"]
        metrics=study["metrics"]
        base,forced=metrics["base"],metrics["eligible"]
        assert metrics["frozen"]["applied"]==metrics["protected"]["applied"]==0
        assert study["openings"]==base["win"]==forced["win"]==20
        assert len(detail["rows"])==forced["applied"]==2
        assert {p["prediction"]["seed"] for p in study["opportunities"]}=={r["seed"] for r in detail["rows"]}
        for row in detail["rows"]:
            choice=row["visibleAtChoice"]
            assert choice["name"]=="折光" and choice["round"] in (12,13)
            assert 0<row["postActionOnly"]["first"]["saleCommand"]-choice["decision"]<=2
        fact("多人 四人 标准模拟 杰西卡 莱塔尼亚 折光 复奏 抓牌 反售 成型",
             "独立开发 20 局，只有两次首次判定可付费改购。强制买折光后，两次都在随后两步内选择卖出该牌。"
             f"通关均为 20 局，最终成型 {base['formed']}→{forced['formed']}。核对能否上场及撤下复奏后的羁绊。"
             "出售指令不能证明到账。样本不足以禁买折光，结果仅供训练复盘。",diagnosis)
    follow=diagnosis.with_name("uid_followup.json")
    if follow.is_file():
        assert checksum(follow)=="a049a76eb3da398f12d74a7c58f0cc8040cfa728357ff131b057a1c41879b312"
        doc=get(follow)
        t=doc["training"]["totals"]
        assert doc["diagnosticOnly"] and doc["training"]["inspected"]==40
        assert t["n"]==t["purchaseConfirmed"]==8 and t["deployedSelections"]==0
        assert t["soldAnyRound"]==t["saleSelectionsWithoutReceipt"]==7
        ledger=ROOT/"runs/desktop/assessment069/training/summary.json"
        if ledger.is_file():
            assert checksum(ledger)=="cc5bb1bf31c0386163377ceb5d39361183669d175b5a0dd9794e6d57d0ec82c5"
            trace=get(ledger)
            assert trace["retrospectiveOnly"] and not trace["deploy"] and not trace["modelFit"]
            assert trace["starts"]==len(trace["rows"])==8 and trace["sold"]==7 and trace["held"]==1
            sales=[r for r in trace["rows"] if r["sell"]]
            assert len(sales)==7 and all(r["sell"]["action"]==dict(kind="sell",uid=r["uid"]) and
                r["sell"]["after"]==r["sell"]["before"]+1 and r["netCardOnly"]==-2 for r in sales)
            fact("多人 标准模拟 杰西卡 莱塔尼亚 抓牌 购买 部署 合成 反售",
                 "40 个训练开局有 8 次可比的强制改购。重放核实 7 张从手牌卖出，单张买入 3 金、实收 1 金，"
                 "另 1 张留手。4 局有足时且合法的直接部署机会，卖出当步仍可上场的仅 3 局。",ledger)
            trial=ROOT/"runs/desktop/assessment070/training/summary.json"
            if trial.is_file():
                assert checksum(trial)=="d8d31839579c37428a1244b37a05c38d8273f37c8bba056f3be739dc1e7ac383"
                study=get(trial)
                assert study["retrospectiveOnly"] and not study["deploy"]
                assert study["pairs"]==study["actualField"]==len(study["rows"])==3 and not study["retainedToPrepEnd"]
                assert {(x["seed"],x["uid"]) for x in study["rows"]}=={(r["seed"],r["uid"]) for r in sales if r["directAtSale"]}
                assert sorted(r["field"]["sale"]["delayChoices"] for r in study["rows"])==[1,1,10]
                assert all(r["field"]["pivot"]["action"]==dict(kind="field",uid=r["uid"]) and
                           r["field"]["sale"]["round"]==r["field"]["pivot"]["round"] for r in study["rows"])
                fact("多人 四人 标准模拟 杰西卡 莱塔尼亚 折光 反售 部署 成型",
                     "把原定反售改成同一张折光直接上场，3 局均成功部署，随后分别隔 1、1、10 次决策又卖掉。"
                     "没有一张留到当轮整备结束。不要把部署过算作参战。继续核对就绪时的持有、资金和后续核心空位。",trial)
                retained=trial.parent/"retention/summary.json"
                if retained.is_file():
                    assert checksum(retained)=="bc7cf6b47598684773290bb84ed09be34bed675ad0d28377b3c75de19d5551a7"
                    kept=get(retained)
                    assert kept["retrospectiveOnly"] and not kept["deploy"] and kept["newSeeds"]==0
                    assert kept["entered"]==3 and kept["attackedFirstRound"]==1
                    assert all(v["win"]==3 and v["formed"]==1 for v in kept["totals"].values())
                    assert sorted(int(r["arms"]["retention"]["formed"])-int(r["arms"]["sell"]["formed"])
                                  for r in kept["rows"])==[-1,0,1]
                    fact("多人 四人 标准模拟 杰西卡 莱塔尼亚 折光 部署 反售 保留 就绪 成型",
                         "同 3 局改购折光后保护至本轮就绪，3 次进入战斗记录，只有 1 次当轮实际攻击。"
                         "原售、只部署、保留三组均主线 3 胜、末轮成型 1 局。保留后成型一增一减，"
                         "应核对后续核心空位及被替代的干员，不能仅按核心数加分。没有新开局或实机验证。",retained)
        else:
            fact("多人 标准模拟 杰西卡 莱塔尼亚 抓牌 购买 部署 合成 反售",
                 "40 个训练开局有 8 次可比的强制改购。按卡牌编号复核，7 次后来选择过出售，未见部署指令。"
                 "未核实卖出到账和最终持有情况。后续对照应先检查可执行的上场或合成计划。",follow)
    clocks=ROOT/'runs/desktop/assessment079/receipts/clock/report.json'
    if clocks.is_file():
        assert checksum(clocks)=='a335e0bdb2e26e3080f58930433254bb138fa2952d368bf3caa7e0a1ae409c73'
        arms=get(clocks)['all']
        assert [arms[k]['firstCrossings'] for k in ('baseline','tempo','chain')]==[49,56,54]
        assert [arms['chain'][f'trigger_{k}'] for k in ('buy','sell','equip')]==[40,6,8]
        fact('多人 终极模拟 整备 预留 必选奖励 购买 卖出 装备 超时',
             '76 个限时模拟开局里，0.3.2 有 49 个回合挤占就绪预留，chain-1 有 54 个。后者均在被迫领取奖励时首次越线，'
             '之前是购买 40、卖出 6、装备 8 次。要在可选动作前核对奖励耗时，不能指望领奖时再退出。'
             '模拟未完整复刻桌面预算，不能按实机超时计。',clocks)
    protected=ROOT/'runs/desktop/assessment079/xiexu/protect/review.json'
    if protected.is_file():
        assert checksum(protected)=='88e51077fc9c205c08670e9b5bf0b8feb475f9d5f6e3789f7615c3180894f848'
        review=get(protected)
        assert review['counts']['paired']==12 and review['counts']['repeated']==31
        assert [(review['all'][k]['teaching'],review['all'][k]['protected'])
                for k in ('win','hidden','formed')]==[(8,6),(4,2),(0,0)]
        fact('多人 终极模拟 二本谢叙 贾维 角峰 金色 核心 出售 撤下',
             '贾维 12 对同开局，保护场上唯一金色核心、同回合重复提卖就结束整备，主线 8→6，隐藏战 4→2，成型均为 0。'
             '重复提卖触发了 31 次提前结束。需跟踪撤下后的同一张手牌，并把是否出售和是否就绪分开评估。',protected)
    clock=ROOT/'runs/desktop/assessment080'
    holdout=clock/'holdout/summary.json'
    blind=clock/'clock-policy/blind/report.json'
    if holdout.is_file() and blind.is_file():
        assert checksum(holdout)=='3c05a665fe3d0fd2e125720f0411fa95b9e4c747800e3761e63596f28b26f02a'
        assert checksum(blind)=='4333915ade48074eacd1d325c7e9b36cd08e3d5cd30f3df966e4c790885f3d2c'
        study=get(holdout)
        assert len({p['seed'] for p in study['pairs']})==64
        assert [[a[k] for k in ('n','main','hidden','formed')] for c in study['cohorts']
                for a in (c['baseline'],c['candidate'])]==[[52,41,20,5],[52,40,25,5],[12,7,3,0],[12,8,3,0]]
        assert get(blind)['gate'] is False
        fact('多人 终极模拟 13 流派 二本谢叙 限时 成型 clock-1',
             '同一预算下，13 流派各 4 对，0.3.2 到 clock-1 主线 41→40、隐藏战 20→25、终局成型均为 5。'
             '另 12 对谢叙主线 7→8，但两边都没有成型。主线与阵容达成须分开记录。',holdout)
        fact('多人 终极模拟 GPU 训练 clock-1 主线 隐藏战',
             '不限时 192 对独立模拟里，clock-1 主线 190 胜，隐藏战 189 胜。0.3.2 分别为 192 和 190 胜。'
             '贡献差区间跨零，限时组的隐藏战改善不足以替换基线。',blind)
    queue=clock/'queue/baseline/27.json'
    guarded=clock/'queue-guard/baseline/27.json'
    if queue.is_file() and guarded.is_file():
        assert checksum(queue)=='4ffd74b9ce66e2bf4f579d7e68e4f2501965cb6ad99dea9f68aa9f4f77e5780c'
        assert checksum(guarded)=='0f42b8e89c0b84f0f0c8253b14c0147605c1da9d2b3195982398961751c160fc'
        old,new=get(queue)['trace'],get(guarded)['trace']
        assert old[:144]==new[:144] and old[144]['queueCheck']['waiting']
        assert [r['selected']['kind'] for r in old[144:146]]==['sell','offer']
        assert new[144]['queueCheck']['stop'] and new[144]['selected']['kind']=='end'
        fact('多人 终极模拟 帕拉斯助力 卖出 满手 腾格 排队 必选奖励',
             '第 13 轮余 19.777 秒，手牌已满且奖励等空位。卖牌花 6.2 秒、必选奖励再花 5.9 秒，挤占就绪预留 4.323 秒。'
             '模拟中按卖出前的等待状态预留领奖时间就能避开这次越线，但两条路线都未通关。仅一例，不按干员名禁售。',guarded)
    vision=ROOT/'runs/vision/joint081/verification.json'
    if vision.is_file():
        assert checksum(vision)=='fb3d63c8e031b07aa197e1e731fba3b5978638cf8a1122cd0be534c8f236af94'
        score=get(vision)
        first=score['first']
        unique=first['distinct']
        assert score['sameRecordings'] and not score['newCreators'] and not score['canClick']
        assert (score['n'],first['correct'],score['replay']['correct'],unique['n'],unique['correct'])==(150,147,146,99,98)
        assert score['counts']['waiting']==6 and sum(unique['confusion']['waiting'].values())==0
        fact('多人 终极模拟 录像 错例复训 准备就绪 取消准备',
             '同五段录像的新时间点上，首轮判对 147/150，第四轮 146/150。排除近似画面后首轮判对 98/99，'
             '其中没有取消准备样本。拖动、选向时按钮仍可见，不能据此决定就绪或确认轮到本人。',vision)
    waves=ROOT/'runs/vision/joint081/transition-review.json'
    if waves.is_file():
        assert checksum(waves)=='c788e3313268d744f21e263915e00ffd6d0ac62e4e022450fad0cc488bb8ee77'
        scan=get(waves)
        assert scan['sameRecordings'] and scan['offline'] and not scan['canClick']
        all_starts=scan['allStarts']
        assert (all_starts['n'],all_starts['scored'],all_starts['corrected']['falseBattle'],
                all_starts['counter-color']['correct'])==(136,134,37,134)
        fact('多人 终极模拟 录像 开始作战 转场 战斗 计数',
             '按旧识别器选出 17 段开战片段，136 张中 2 张模糊。可判读的 134 张里，加查顶部斜杠和左侧暖色数字后，'
             '提前认成战斗从 37 次降至 0 次。选择策略也有 2/3，不能单看斜杠。这批相邻帧只用于诊断。',waves)
    roster=ROOT/'runs/desktop/assessment081/roster-review/summary.json'
    if roster.is_file():
        assert checksum(roster)=='48a0beda60256f05bae680001ab2d116f31d3c3dd34897617809abcdc2297da9'
        review=get(roster)['special']
        assert [review[k] for k in ('games','uids','coreSales','soldGold','soldBeforeBoard')]==[12,64,38,9,23]
        assert [review['scores'][k] for k in ('main','hidden','ever','formed')]==[2,0,0,0]
        fact('多人 终极模拟 二本谢叙 贾维 核心 出售 上场 成型',
             '贾维 12 局限时离线模拟中主线 2 胜，隐藏战 0 胜，未成型。跟踪 64 个核心牌实例，卖出 38 张，'
             '其中 9 张为金色、23 张此前未上场。需要在相同开局比较保留、上场与卖出后的结果。',roster)
    run=ROOT/'runs/desktop/assessment082'
    rewards=run/'kjerag-review/summary.json'
    outcomes=run/'kjerag/summary.json'
    if rewards.is_file() and outcomes.is_file():
        assert checksum(rewards)=='d6f916f90abd64cb512342df46c2a96050e8cae44487a20b6454e934ed87f999'
        assert checksum(outcomes)=='1cb3e1ca18733090762072d81c02c848ce30d208ae629647af8b46ec8d80abd1'
        held=get(outcomes)['cohorts'][1]
        picks=get(rewards)['new']
        assert [picks[k] for k in ('n','changedChoices','received','fielded','soldBeforeField')]==[32,11,11,6,5]
        assert [[held[arm][k] for k in ('n','main','hidden','alive','formed')]
                for arm in ('baseline','candidate')]==[[32,16,4,24,0],[32,17,4,23,0]]
        fact('多人 终极模拟 二本谢叙 角峰 谢拉格 免费选择 部署 保血',
             '32 对新开局，持角峰时尝试免费补第二名异名谢拉格。改选 11 次均到账，6 次上场，5 次未上场便卖出。'
             '主线 16→17、隐藏战均为 4、本席存活 24→23、成型均为 0。继续追踪部署路径，保留原策略。',rewards)
    sweep=run/'roster-sweep/package.json'
    surplus=run/'roster-sweep/package-surplus.json'
    if sweep.is_file() and surplus.is_file():
        assert checksum(sweep)=='b0d73ab4aba4a15eb169dda3a81f25d3fa3079d85d301fbb394c0d12441f2086'
        assert checksum(surplus)=='a44ee78ba94e6fc04ff988091367344af4ef7d2c235cbe84263b9787c7b96b41'
        targets=[get(p)['summary']['total'] for p in (sweep,surplus)]
        assert [sum(t[k] for t in targets) for k in ('targets','breaks','protected','falseGuard')]==[192,113,113,0]
        fact('多人 核心 卖出 拆阵 雪猎 谢拉格 保护',
             '合成阵容中，角峰、初雪、雪猎恰好维持谢拉格时，卖雪猎可能拆阵。有其他异名成员且卖后仍成型时可保留原选。'
             '两批 192 个售位中拦下 113 个拆阵动作，另外 79 个未误拦。仅核验特定后期条件。',sweep)
    placement=ROOT/'runs/desktop/assessment083/field-audit/verified.json'
    if placement.is_file():
        assert checksum(placement)=='284e849c074df96432579b99ad07a88ca099a236cfd8dd35731498ef64e5f442'
        review=get(placement)
        assert review['strict'] and review['compared']==108 and not review['sourceDrift']
        held=review['cohorts']['unseen']
        assert [[held[arm][k] for k in ('win','hidden','alive','formed')]
                for arm in ('baseline','candidate')]==[[35,14,52,0],[36,15,51,0]]
        assert [review['receipts'][k] for k in ('receipt','immediateActive','saleThenAbsent')]==[11,0,10]
        fact('多人 终极模拟 二本谢叙 角峰 谢拉格 部署 第三人 保留',
             '免费改选后优先部署，108 对中 11 张均上场，未立即激活谢拉格，10 张随后售出。'
             '64 对新开局仅 4 对触发，主线 35→36、隐藏战 14→15、本席存活 52→51、成型均为 0。'
             '下一步先核对第三名异名成员的抓取、保留和部署空间。保留原策略。',placement)
    negatives=ROOT/'runs/vision/joint083/supply/public-recipe.json'
    if negatives.is_file():
        assert checksum(negatives)=='6f05cef7a63d3141a9c26e437f8f4ba1ff3e54604029730933829b27ba79c135'
        study=get(negatives)
        assert study['modelEqual'] and not study['deployable'] and len(study['holdout']['added'])==37
        assert study['holdout']['transitions']=={'unknown->other':28,'other->other':33}
        assert len(study['originalInSample']['regressions'])==1
        fact('多人 道具补给 机密商店 本人 录像 识别 复训',
             '含本人提示或确认按钮的机密商店画面也可能与道具补给相似。37 张拒识负例复训后，'
             '独立作者负例从 33/61 提至 61/61，但原有战术页新增一次拒识。缺少独立标准补给本人正例，仍需人工处理。',negatives)
    bond=ROOT/'runs/desktop/assessment084/bond-audit/verified.json'
    if bond.is_file():
        assert checksum(bond)=='530e1c98b952ca91be9428a5c170c7db0aa7bd934f6b9e21d3f66b9cb6584e32'
        review=get(bond)
        assert review['strict'] and review['compared']==108 and not review['sourceDrift']
        acts=[e for e in review['events'] if e['kind']=='field' and e['immediate']]
        assert len(acts)==42 and sum(e['activeAtEnd'] for e in acts)==14
        assert [(e['round'],e['name']) for e in acts if e['index']==49 and not e['activeAtEnd']]==[(6,'角峰'),(8,'复奏')]
        fact('多人 终极模拟 二本谢叙 谢拉格 叙拉古 第三人 保留 卖出',
             '108 对模拟中，补上第三名异名干员后立即激活 42 次，整备结束仅 14 次仍有效。'
             '同一开局曾在第 6 回合卖角峰、第 8 回合卖复奏，两次均拆掉刚激活的羁绊。'
             '训练时分别记录上场、即时激活、整备结束仍生效和最终双羁绊成型。',bond)
    routed=ROOT/'runs/desktop/assessment084/router/evaluation.json'
    if routed.is_file():
        assert checksum(routed)=='690c0ea9f317f159fb8db59b81a5d041642e82cb5d3bc87c7187bdfaa91b8934'
        comparison=get(routed)
        assert comparison['offline'] and not comparison['deployable'] and not comparison['deviceInputs']
        assert [[comparison['totals'][arm][k] for k in ('win','hidden','alive','formed')]
                for arm in ('baseline','candidate','router')]==[[36,5,48,0],[31,6,44,0],[36,4,51,0]]
        fact('多人 终极模拟 二本谢叙 抓牌 谢拉格 叙拉古 保留 隐藏战',
             '64 对新开局中，一律优先购买和部署时主线从 36 胜降至 31 胜。'
             '用 44 对旧开局训练的选择器保住 36 胜，本席存活 48→51，隐藏战 5→4，双羁绊成型均为 0。'
             '不要据此切换默认模型。下一轮单独对照整备期保留刚激活的羁绊。',routed)
    fit=ROOT/'runs/vision/joint084/supply/reviewed.json'
    if fit.is_file():
        assert checksum(fit)=='8c4833a7a408a3482e2adba9c421afaf16fa540bdd826a5a7e71620ea1788da6'
        replay=get(fit)
        assert replay['weightEqual'] and not replay['deployable'] and not replay['independentStandardPositive']
        assert [len(p['added']) for p in replay['holdout']['passes']]==[37,0]
        assert not replay['originalInSample']['regressions']
        for groups,size in ((list(replay['folds'].values()),161),([replay['holdout']],61)):
            assert sum(g['frames'] for g in groups)==size
            assert all(set(g['transitions'])<={'other->other','unknown->other'} for g in groups)
        fact('多人 道具补给 录像 本人 战术页 权重 复训',
             '五段旧录像按作者分组。在非补给类保留一半权重给原始归档，第一轮加 37 张错例，第二轮没有新错例。'
             '原归档 5 张均未退化，按作者留出 161 张和宽屏 61 张非补给画面均判对。'
             '同批复查不能证明本人轮次识别和入库成功，继续人工处理。',fit)
    retention=ROOT/'runs/desktop/assessment085/keep-audit/summary.json'
    alternate=retention.parents[1]/'alternative/result.json'
    selector=retention.parents[1]/'retention-model/evaluation.json'
    if retention.is_file() and alternate.is_file() and selector.is_file():
        assert checksum(retention)=='8a118521399848037f446c6ada6b42b5dd317a977b1ad43df5311be0662e6851'
        assert checksum(alternate)=='041b2b9a76184a49d72383dda7c4415041c127ef99e203c8e9eb601166fc4b50'
        assert checksum(selector)=='ab49fce399e2c225a7f5b0d6add58e583f8b6dc3e804a34cbab1bf64726f305d'
        samples=get(retention)
        assert [[r[k] for k in ('jobs','triggered','hits','retained')]
                for r in (samples['replay'],samples['fresh'])]==[[21,21,31,31],[64,7,12,12]]
        totals=get(alternate)['totals']
        assert [[r['win'] for r in group] for group in totals]==[[7,3,7],[31,32,31]]
        assert [r['hidden'] for r in totals[1]]==[9,8,8]
        fact('多人 终极模拟 二本谢叙 谢拉格 叙拉古 卖出 保留 整备',
             '本轮补齐三名异名成员后若拟出售其中一名，先看余时、可买牌及空位。'
             '直接结束整备保住 43 次羁绊，但 21 个失效开局的主线从 7 胜降至 3 胜。'
             '另 64 对仅 7 对触发，主线 31→32，隐藏战 9→8。避免把刚激活设成无条件结束整备的信号。',retention)
        result=get(selector)
        assert not result['deployable'] and not result['independent'] and result['reused']['triggered']==7
        assert result['reused']['scores']==dict(win=31,alive=47,hidden=9,formed=0)
        fact('多人 二本谢叙 保留 抓牌 余时 改选 复训',
             '跳过拆阵出售后按原模型分数重选，问题组主线 7 胜，复查组主线 31 胜、隐藏战 8 胜。'
             '用 21 组训练的选择器在同批 64 局复查里主线 31、存活 47、隐藏 9、成型 0。'
             '只在后续新开局验证，暂不更换默认模型。',selector)
    forward=ROOT/'runs/desktop/assessment086/forward/evaluation.json'
    if forward.is_file():
        assert checksum(forward)=='8ccc29780eb7966793623d8384eb8f29bd5b234909945b597389d497d01006d7'
        result=get(forward)
        assert not result['deployable'] and result['deviceInputs']==0 and result['training']==28
        assert result['new']==64 and len(result['triggers'])==9
        assert [[result['totals'][arm][k] for k in ('main','hidden','alive','formed','overBudget')]
                for arm in ('baseline','candidate')]==[[27,7,44,0,0],[26,7,45,0,0]]
        fact('多人 四人终极 二本谢叙 抓牌 卖出 余时 保留 训练',
             '28 局训练后在另 64 个开局前向验证。9 局遇到拆阵选择，2 局改为结束整备。'
             '主线 27→26，隐藏战 7→7，本人存活 44→45，严格成型均为 0。'
             '存活增加仍会丢主线，保留原策略。',forward)
    compact=ROOT/'runs/vision/joint086/supply/evaluation.json'
    if compact.is_file():
        assert checksum(compact)=='075ad61eaf42ca728efee26a4c532648605d8e0604087acd25ea6ab94764bc15'
        result=get(compact)
        assert result['newLabels']==5 and not result['independent'] and not result['deployable']
        assert result['compact']['archive']['falsePeer']==1 and result['compact']['authorOut']['unknown']==22
        assert [result['full'][k]['correct'] for k in ('archive','authorOut','wide','cross')]==[5,163,64,53]
        fact('多人 补给 机密商店 录像 复训 识别 确认',
             '五段录像新增 5 张易混画面标注。只看标题和六格的简化模型在按作者留出的 163 张中拒识 22 张，'
             '还把历史其他页面误判成队友补给。保留完整特征。机密商店的本人提示、灰格或同名道具均不能证明标准补给入库。',compact)
    exchange=ROOT/'runs/desktop/assessment087/exchange-fit/evaluation.json'
    if exchange.is_file():
        assert checksum(exchange)=='6d3c0fe9e990c00cb9a75fcfa71948b7e38a1bcee0b23a068bf64e6a29e736a1'
        result=get(exchange)
        assert not result['deployable'] and not result['independent'] and result['training']==13
        assert result['targets']==['win','hidden','alive','formed'] and not result['deviceInputs']
        old,new=result['leaveOneOut'],result['retrospective']
        assert [old['games'],new['games'],old['swaps']+new['swaps'],old['improved']+new['improved']]==[18,32,29,7]
        assert [new['totals'][k] for k in ('baseline','candidate','routed')]==[[13,1,24,0],[14,1,25,0],[13,1,24,0]]
        fact('多人 四人终极 二本谢叙 满员 替补 换人 羁绊 成型 训练',
             '满员换人要核对当轮可上场的替补和剩余时间，还要复查回合结束时的羁绊。'
             '50 对模拟开局中 29 次替补登场均即时提高目标进度，轮末仍高于换人前的仅 7 次。'
             '32 对追加开局主线 13→14，严格成型仍为 0。13 局拟合的选择器事后回测未触发，保留原策略。',exchange)
    visibility=ROOT/'runs/desktop/assessment087/video-fit/phase/metrics.json'
    if visibility.is_file():
        assert checksum(visibility)=='86d301ebb974351978ac0f049958ba00e72d6af23bc785124bb11301c0da7096'
        result=get(visibility)
        assert not result['deployed'] and not result['deviceInputs'] and result['n']==145
        assert [result[k]['overall']['correctKnown'] for k in ('video','author')]==[117,99]
        assert result['author']['overall']['confusion']['other']['unknown']==28
        assert sum(p['bothCorrect'] for p in result['video']['waitingThenReady'])==4
        fact('多人 就绪 准备 等待 取消 录像 识别 回执 复训',
             '同一按钮须结合顶部阶段和底部等待提示判断。五段录像的 142 个明确样本按录像留一判对 117 个，'
             '按作者留一判对 99 个，后者把全部 28 个其他页面留作未知。等待画面变回准备不能证明谁取消了就绪，'
             '也不能作为补点或提交成功的依据。',visibility)
    protection=ROOT/'runs/desktop/assessment088/hold-evaluation.json'
    if protection.is_file():
        assert checksum(protection)=='359fca02315263dfacb20d8ed40d9e612bf07efb458cfe829cc54aa0cbf4ae9b'
        result=get(protection)
        broad,narrow=(result[k]['groups'] for k in ('hold','close'))
        assert [q[k]['n'] for q in (broad,narrow) for k in ('reused','new')]==[20,48,20,32]
        assert [broad['new'][arm]['win'] for arm in ('baseline','candidate')]==[25,23]
        assert sum(q['candidate']['refresh'] for q in broad.values())==90
        assert narrow['reused']['candidate']['formedAtRoundEnd']==1 and not narrow['new']['first']
        fact('多人 四人终极 二本谢叙 奥斯塔 满员 替补 成型 刷新',
             '满员补位后不要只为了保住暂时的羁绊反复刷新。四人终极模拟的 20 对旧开局和 48 对新开局中，'
             '广泛保护累计改选刷新 90 次，新开局主线 25→23。只在已成型且即将拆阵时收手，'
             '保住旧样本第 9 轮的奥斯塔，第 10 轮又失去成型，另 32 对新开局未触发。两种策略均未采用。',protection)
    dense=ROOT/'runs/desktop/assessment088/visibility/result-dense/metrics.json'
    if dense.is_file():
        assert checksum(dense)=='9e73ff5837aade093dd01fda54d963bdddde012ec8cd56bd7606db3382cb02c9'
        result=get(dense)
        assert result['offline'] and not result['deployed'] and not result['deviceInputs'] and len(result['scales'])==39
        text=result['metrics']['text']
        assert [text[k]['correctKnown'] for k in ('legacy','hold','sparse')]==[133,186,60]
        assert text['hold']['known']==190 and text['hold']['unknownAccepted']==2 and not text['hold']['falseReady']
        fact('多人 就绪 准备 等待 录像 错例 复训 识别',
             '重复看同局录像时先按作者留出整局，再分开统计陌生页面和相似画面。五段录像补标 400 帧，'
             '39 档字形复核在 190 张明确留片中判对 186 张、拒判 4 张，10 张模糊留片有 2 张误作其他页面。'
             '稀疏去重后 61 张明确留片判对 60 张。没有新局盲测，识别结果不能授权点击。',dense)
    cross=ROOT/'runs/desktop/assessment089/training/summary.json'
    if cross.is_file():
        assert checksum(cross)=='b4c648f14a1bf2b439829a20189185a112dc941e91f2f6d7a9ea9e9fe8e6d8fb'
        seen,fresh=get(cross)['cohorts']
        assert [seen['paired'],fresh['paired']]==[1,16]
        assert [seen[a]['formed'] for a in ('baseline','candidate')]==[0,1]
        for arm in ('baseline','candidate'):
            assert not seen[arm]['main'] and not seen[arm]['hidden']
            assert [fresh[arm][k] for k in ('layouts','ever','main','hidden','alive')]==[208,0,6,1,11]
        fact('多人 四人终极 二本谢叙 角峰 奥斯塔 跨轮 满员 成型',
             '跨轮保阵要同时看下一轮和最终战果。旧样本第 9 轮保住奥斯塔后，第 10 轮升本又要卖角峰。'
             '每轮保护可以保住这局最后整备的阵容，仍未获胜。16 对新模拟每组 208 次整备末均未严格成型，'
             '两组主线均胜 6 局、隐藏战均胜 1 局。缺少成型后的有效对照，未启用跨轮改选。',cross)
    residual=ROOT/'runs/desktop/assessment089/supply/verified.json'
    if residual.is_file():
        assert checksum(residual)=='6cbd49795bc9233aa53093db3a289a61f72cc171d4e8c0310f13a009852a20f2'
        proof=get(residual)
        assert proof['offline'] and not any(proof[k] for k in ('canClick','receiptVerified','deviceInputs'))
        assert [proof[k] for k in ('uniqueFrames','alignedOld','freshIndices','reviewed','residual','peerAndResidual')]==[2448,399,2049,26,5,3]
        assert proof['full']=={'other':26}
        fact('多人 补给 轮到你选 确认选择 队友 录像 识别',
             '识别本人补给前先核实页面和当前操作权。五段旧录像的 2448 张画面中，复核的 26 张相似画面均为其他页面。'
             '5 张在本人提示消失后仍显示确认文字，其中 3 张已轮到队友。这些只作反例，不能据此推断入库或补点。',residual)
    eyes=ROOT/'runs/desktop/assessment090/vision/verified.json'
    if eyes.is_file():
        assert checksum(eyes)=='d792daacad1737dbc2261517e5db24102b3a60e340ca2f9d3495af229951b10c'
        metrics=get(eyes)['metrics']
        for split,n,known,correct,before,after in [('hold',200,190,186,2,0),('newHold',110,90,76,17,1)]:
            for arm,count in [('initial',before),('predicted',after)]:
                check=metrics[split][arm]['all']
                assert [check[k] for k in ('n','known','correctKnown','unknownAccepted')]==[n,known,correct,count]
        assert metrics['novel']['predicted']['all']['falseReady']==1
        fact('多人 录像 观战 灰色 眼睛 就绪 误判',
             '观战时右上角仍可能显示准备。旧录像的观战拒判实验中，200 张旧留片的未知误接纳从 2 降到 0，'
             '110 张新增留片从 17 降到 1。仍有一张灰色观战画面误判准备。需要另采灰色观战与普通灰色控件作对照，'
             '不能凭准备按钮授权点击。',eyes)
    next_card=ROOT/'runs/desktop/assessment090/training/summary.json'
    if next_card.is_file():
        assert checksum(next_card)=='a3faf10eb11be4ac65c5992b28afbe1777533f1822335177637777dd01a2754a'
        pair,=get(next_card)['pairs']
        assert pair['style']=='xiexu' and pair['seed']==1808119500
        for arm,passed,formed in [('baseline',11,False),('candidate',13,True)]:
            assert [pair[arm][k] for k in ('verified','passed','formed','win','hidden')]==[True,passed,formed,False,False]
        fact('多人 四人终极 二本谢叙 满员 角峰 奥斯塔 伊桑 跨轮 拆阵',
             '旧开局第 10 轮有 5 金。只拦卖角峰会改卖奥斯塔。每步重读并过滤拆阵选项后买入伊桑，随即又卖出。'
             '保阵组与直接结束整备的旧参照均通过 13 轮，主线和隐藏战均未获胜。只有一个开局，'
             '不要将买入伊桑固化为保阵规则。',next_card)
    gray=ROOT/'runs/desktop/assessment091/gray/verified.json'
    if gray.is_file():
        assert checksum(gray)=='a5f001fb35b73598890c775a9232ae1c34a8de1b1217e94343282c68a8ad9eda'
        result=get(gray)
        assert result['offline'] and result['deviceInputs']==0
        for category,n,hits in [('eye',9,9),('ready',34,0),('waiting',49,0)]:
            group=result['archive'][category]
            assert (group['n'],group['triggered'])==(n,hits)
        for category,n,hits in [('G',4,4),('O',40,0),('S',12,0)]:
            group=result['againstAll'][category]
            assert (group['n'],group['hits'])==(n,hits)
        fact('多人 录像 灰色 观战 眼睛 准备 复核',
             '标注整备帧时先查观战眼睛的轮廓。去掉颜色限制后，旧留片 9 张眼睛均被标出，'
             '34 张准备和 49 张等待均未触发。在同批录像的去重补样中标出 4 张灰色眼睛，52 张对照未触发。'
             '补样偏向高分画面，无法估计自然召回率。只标记待复核，低分也不能证明可操作。',gray)
    supply_turn=ROOT/'runs/desktop/assessment092/supply/verified.json'
    if supply_turn.is_file():
        assert checksum(supply_turn)=='ec61630bb437a472551c10c4ea908ddd70d2b2fd76e87b384d47cc1eac08d407'
        result=get(supply_turn)
        assert result['offline'] and not result['deviceInputs'] and not result['canClick']
        assert result['frames']==26573 and result['verifiedPersonalReceipts']==0
        first,last=result['peers']
        assert all(t['turn']=='peer' and t['names'][2]==t['names'][4]=='伪装服' for t in (first,last))
        assert not first['soldSlots'] and last['soldSlots']==[1,4]
        fact('多人 标准模拟 道具补给 队友 同名 选格 确认 入库',
             '标准模拟同一页的第 3 和第 5 格都能出现伪装服。队友回合里，第 1 和第 4 格被取走，'
             '不能据此推断本人已选或装备已入库。标注时保留格号和前后状态，另查本人轮次、选中、确认与装备栏变化。'
             '五段终极录像中加密筛查 26573 帧标题，仍缺标准模拟本人完整回执。',supply_turn)
    low_cash=ROOT/'runs/desktop/assessment093/core/review.json'
    if low_cash.is_file():
        assert checksum(low_cash)=='ec11340812bb148fbc804ab1c31dc83a568faf4bef2dc664b1dd8848d7bedfae'
        result=get(low_cash)
        assert result['offline'] and not result['deviceInputs'] and not result['unseen']
        assert (result['independentOpenings'],result['formedOpenings'],result['fullRuns'])==(6,1,21)
        sales=result['sales']
        assert len(sales)==8 and sum(t['immediate'] for t in sales)==5
        assert sum(any(place=='board' for _,place in t['later']) for t in sales)==3
        assert sum(t['sellType']=='sell+award' and t['name']=='伊桑' for t in sales)==2
        other=result['otherFive']
        assert [(other[a]['win'],other[a]['hidden']) for a in ('original','end')]==[(3,0),(2,1)]
        fact('多人 四人终极 二本谢叙 低金 买牌 反售 伊桑 温蒂 补位',
             '六个旧开局中，满编后首次买入非目标干员且仅余 0 至 2 金的 8 笔交易，有 5 笔下一步就卖出，'
             '另外 3 张后来上场。两次卖伊桑还拿到另一张牌。先查奖励和实际补位，不能只按余钱拦买。'
             '五个未成型开局改为遇此条件直接结束整备，主线通关从 3 次降到 2 次，隐藏胜从 0 次增至 1 次。'
             '样本重复使用，暂不改线上策略。',low_cash)
    reassigned=ROOT/'runs/desktop/assessment094/core/styles-after.json'
    if reassigned.is_file():
        assert checksum(reassigned)=='57e8489962db1b47ac6a0672b18d776e9a5a591a7da27174574fbf45ebaaab3a'
        rows=get(reassigned)['rows']
        assert len(rows)==104 and len({r['style'] for r in rows})==13
        assert sum(r['blocked'] for r in rows)==52
        assert all(r['blocked']==(r['outcome']=='pair' and r['purchases'] in (4,6)) for r in rows)
        fact('多人 四人终极 同名 精英 核心卡 手牌 换位 卖出 身份冲突',
             '异常重读后，同名核心从手牌两格消失，新位置的两张普通牌都可能是误读的精英。'
             '即使第三张无关手牌也发生变化，仍须核对原阶级、装备和新旧身份。'
             '按 13 个流派各取首张核心卡，合成状态中 52 个疑似降级的出售候选被拦下，52 个对照保留原判。'
             '这项实验只测身份保护，不能推断实际误卖率或阵容胜率。',reassigned)
    spectator=ROOT/'runs/desktop/assessment094/terminal/package-adb-realb.json'
    if spectator.is_file():
        reference=spectator.with_name('package-adb-real093.json')
        old,new=get(reference),get(spectator)
        assert all(r['offline'] and not r['deviceInputs'] and not r['verifiedLive'] for r in (old,new))
        a,b=old['cases']['r4a'],new['cases']['r4a']
        assert a['pixelSha']==b['pixelSha'] and a['terminalCheck']==b['terminalCheck']==dict(
            expected=3,observed=3,mobileBanner=True,signals=['Battle.InProgress'],samePixels=True)
        assert a['result']['submitted'] and 'result' not in b and '观战' in b['reason']
        assert b['failure']['input']=='sent' and len(b['memory'])==1 and b['memory'][0]['kind']=='touch'
        assert '不重复' in b['retry'] and new['cases']['normal']['result']['submitted']
        fact('多人 标准模拟 回执 观战 作战 同回合 就绪',
             '游戏显示作战且回合一致，仍可能是队友的画面。模拟器第 3 回合的一张观战截图同时带有作战信号。'
             '用它模拟点击之后的画面，旧版误记为已就绪，新版保留已发点击并拒绝确认。'
             '遇到这种情况先回本人视角核对，避免二次提交。此次离线切帧不能说明实际对局发生过这次误判。',spectator)
    brief=ROOT/'runs/desktop/assessment095/terminal/summary-rebuiltfinal.json'
    if brief.is_file():
        report95=get(brief)
        assert report95['deviceInputs']==0 and set(report95['layouts'])=={'pc','adb'}
        for platform,layout in report95['layouts'].items():
            assert layout['oneFrameFalseAcceptance']==dict(old=2,new=0)
            assert len(layout['rawNarrow'])==4 and all(
                row['oldFrames']>=16 and row['newFrames']==1 for row in layout['rawNarrow'])
            pair=[]
            for build in ('oldb','rebuiltfinal'):
                name=f'package-{platform}-{build}'
                source=brief.with_name(name+'.json')
                assert checksum(source)==report95['files'][name]
                record=get(source)
                assert record['offline'] and not record['deviceInputs'] and not record['verifiedLive']
                pair.append(record['cases'])
            for route in ('brief-direct','brief-nested'):
                prev,current=(cases[route] for cases in pair)
                assert prev['pixelSha']==current['pixelSha'] and prev['result']['submitted']
                assert 'result' not in current and '观战' in current['reason'] and current['afterCaps']==1
                assert len(current['memory'])==1 and '不重复' in current['retry']
        fact('多人 就绪 瞬时观战 回执 重复点击',
             '就绪后即使只出现一帧观战横条，也应先切回本人视角核对，避免重复点击。'
             'PC 和模拟器的 4 条离线切帧用例中，原先都会把随后的同回合等待画面当作成功回执。'
             '现在均在首帧保留已发记录并停止确认。这组构造序列不能用来估计实机误判率。',brief)
    clipped=ROOT/'runs/desktop/assessment096/receiptB/096-finalB-report.json'
    if clipped.is_file():
        for prior,now,wrong in [('095-baseline','096-finalB',16),('095-shortA','096-shortB',8)]:
            pair=[]
            for name in (prior,now):
                meta=get(clipped.with_name(name+'-report.json'))
                path=clipped.with_name(name+'.json')
                assert meta['file']==path.name and meta['sha']==checksum(path)
                sample=get(path)
                assert sample['offline'] and not sample['verifiedLive'] and not sample['deviceInputs']
                assert sample['complete'] and set(sample['cases'])==set(meta['cases'])
                pair.append((meta,sample['cases']))
            (first,a),(last,b)=pair
            assert set(a)==set(b) and all((a[k]['before'],a[k]['after'])==(b[k]['before'],b[k]['after']) for k in a)
            failures=[k for k,v in first['cases'].items() if v['status']=='false']
            assert len(failures)==wrong and not last['labels'].get('false')
            assert all(a[k]['result']['submitted'] and not b[k].get('result') for k in failures)
            if now=='096-finalB':
                assert not last['deviations'] and last['count']==60
                assert b['standard1-direct']['result']['readyProof']['round']==1
                assert b['correct11-nested']['result']['readyProof']['round']==11
            else:
                assert len(b)==12 and last['labels']['conservativeTrue2']==2
        fact('多人 终极模拟 就绪 回合 观战 误读',
             '同一界面可能在按键前和等待画面都把第 11 回合读成 1。重复读到同一个数字仍需检查完整数字区域。'
             '两组共 72 条 PC 内存回放中，复核挡住了原有的 24 次错误确认，也拒绝了两条高度压缩的真第 2 回合。'
             '多条回放共用终态图，不能按独立对局统计。未确认时核对本人棋盘，不要再次提交。',clipped)
    alpha040=ROOT/'runs/desktop/assessment097/eval/summary32.json'
    if alpha040.is_file():
        study=get(alpha040)
        assert study['offline'] and study['deviceInputs']==0 and not study['trial'] and not study['search']
        for name,metrics,expected in (
            ('n20',('main','allHidden','hiddenBranches'),[(32,31,191),(32,30,190)]),
            ('shared',('main','hidden'),[(32,32),(32,32)]),
            ('coop',('main','hidden'),[(31,30),(32,32)]),
        ):
            pair=[study['groups'][name][key] for key in ('old','new')]
            assert all(v['n']==32 and v['reverseNetProfit'] is None for v in pair)
            assert [tuple(v[k] for k in metrics) for v in pair]==expected
        fact('AlphaArk 0.4.0 0.3.2 复奏 联合模拟 终极模拟 单人 N20 隐藏核心',
             '每组 32 个开局，同一新版引擎和站位。单人主线均通过，六隐藏全清 31→30。'
             '固定三名新版模型队友，只换复奏席，两版隐藏均 32/32。四席连同配套开关一起切换时隐藏 30→32。'
             '后两组共用新版样本。多人可先选 0.4.0，单人保留 0.3.2 对照。没有桌面整局胜率或倒转净收益证据。',alpha040)
    audit=ROOT/'runs/desktop/assessment098/training'
    samples=[audit/name for name in ('gpu-precise.json','gpu-8.json')]
    if all(p.is_file() for p in samples):
        for p,expected in zip(samples,[(2,2042,546,48),(8,8368,2350,185)]):
            row=get(p)
            assert row['passed'] and row['deviceInputs']==row['optimizerSteps']==0
            assert row['top1Changes']['full']['all']==0 and row['parameters']==1779204
            assert (row['matches'],row['decisions'],row['bonusDecisions'],
                    row['top1Changes']['noTeam']['bonus'])==expected
        fact('AlphaArk 0.4.0 联合模拟 复奏 队友 训练 PPO',
             '四席终极模拟 2+8 局。移除队友快照后复奏席 2896 个多选局面的首选变了 233 次。'
             '这是同局面动作变化，未验证胜率差。续训须保留卡池、布局、换人输入，并在桌面可见信息下另做配对盲测。'
             '这一步只验证了反向传播。',ROOT/'docs/AlphaArk训练与追赶实验.md')
    trial=ROOT/'runs/desktop/assessment099/training'
    scores=[trial/'screen.json',trial/'teacher.json']
    if all(p.is_file() for p in scores):
        masked,full=map(get,scores)
        assert masked['matches']==full['matches']==128 and full['reference']=='full'
        assert masked['student']==full['student']=='b08ddc2c81de02870d12d7337bfd9360059d858738180d5a9b45cd6019b2adb0'
        for result,base in ((masked,118),(full,123)):
            assert result['scores']['hcl']['base']==base and result['scores']['hcl']['candidate']==124
            assert result['scores']['hcl']['exactTwoSided']>.05
        assert masked['scores']['hcl']['losses']==[990060052]
        fact('AlphaArk 0.4.0 复奏 蒸馏 队友快照 终极模拟 隐藏核心',
             '128 个同种子开局，复奏缺少显式队友快照时原版隐藏通过 118 次，动作头微调版 124 次。'
             '完整原版 123 次。不能确认领先。复盘 990060052 的进隐藏退步，下一批需校验仅考虑自己持牌的卡池估计。'
             '模拟仍保留共享卡池信息，未部署，未测实机时限和倒转净收益。',ROOT/'docs/AlphaArk训练与追赶实验.md')
    lessons=[]
    skills={s['id'] for s in ops['skills']}
    for s in ops['skills']:
        single=next(q for q in report['perPlan'] if q['skills']==[s['id']])
        refs=[ops['sources'][k] for k in s['sources']]
        assert all(not r.get('excluded') for r in refs)
        lessons.append(dict(id=s['id'],name=s['name'],when=s['when'],action=s['action'],stop=s['stop'],
                evidence=[r.get('url') or r['detail'] for r in refs],
                n20=dict(n=single['episodes'],passed=single['passed'],started=single['started'])))
    updated={}
    study_path=LAB/'n20/cloud-study.json'
    study=get(study_path) if study_path.is_file() else {}
    dates=[]
    for p in sorted((STORE/'daily').glob('*.json')):
        log=get(p)
        if log['status']=='ok':dates.append(log['date'])
        for e in log['entries']:
            ref=index[(e['bvid'],e['part'])]
            if ref['review']!='已审阅' or e['review']!='已审阅' or not all(e.get(k) for k in ('when','action','stop')):continue
            assert set(e['skillIds'])<=skills
            status='待对照'
            if ref['url']==study.get('source') and study['sourceFile']==checksum(p):
                v=study['summary']
                status=f"单人 N20 初筛 {v['control']['n']} 个开局。三组平均奇迹峰值分别为 " + '、'.join(str(v[k]['peakMiracle']) for k in ('control','cloud','starHelper'))+'。多人及充能效率待验证'
            if (e['bvid'],e['part'])==('BV1Cx2jzpEuV',1):
                status=late_cloud_study(p,ref['url'])
            updated[ref['url']]=dict(date=log['date'],url=ref['url'],title=e['title'],scope=e['mode'],
                season=e['season'],evidence=e['evidence'],skills=e['skillIds'],when=e['when'],action=e['action'],
                stop=e['stop'],status=status)
    return dict(version=1,game=ops['game'],live=False,sourceHash=checksum(STORE/'sources.json'),
         lastSuccessfulSearch=max(dates,default=None),facts=facts,lessons=lessons,updates=list(updated.values()),
         styles=[{key:s[key] for key in ('id','name','aliases','commander','core','steps','risk','pivot','status')} for s in styles])

def markdown(k):
    lines=['# 卫戍协议运营知识库','',
           '优先按模式和当前局面选用。这里的训练结果来自离线模拟，资料中的手法均需按适用条件验证。','',
           '[可追溯来源](SOURCES.md) · [开局与保血](../notes/opening.md) · [倒转经济](../notes/economy.md)','',
           '训练证据标明本机存档路径。公开仓库只保留汇总，未附带原始对局和权重。','',
           '## 已知结果与反例','']
    for f in k['facts']:
        lines.extend([f"**{f['topic']}**　{f['text']}<br>",f"本机存档　`{f['evidence']}`",''])
    lines+=['## 每日补充','']
    for u in k['updates']:
        lines.extend([f"{u['date']}　[{u['title']}]({u['url']})　{u['season']} · {u['scope']}",
            ''.join(u[k].rstrip('。')+'。' for k in ('when','action','stop','status')),''])
    lines+=['## 训练技能','',
            '每项单独放入同一批苏苏洛 N20 开局，记录平均通过回合数。这个数值不代表完整阵容在实机中的胜率。','']
    for s in k['lessons']:
        refs=' · '.join(f"[来源 {i+1}]({url})" if url.startswith('https://') else f"本机存档 `{url}`"
                        for i,url in enumerate(s['evidence']))
        lines.extend([f"### {s['name']}","",f"{s['when']}。{s['action']}。{s['stop']}。",
            f"单项训练 {s['n20']['n']} 局，平均通过 {s['n20']['passed']:.2f} 回合。{refs}",''])
    lines+=['## 流派与转阵','']
    for s in k['styles']:
        lines.extend([f"### {s['name']}","",f"核心参考　{'、'.join(s['core'])}","",
            ' '.join(s['steps']),s['pivot'],s['risk'],''])
    return '\n'.join(lines).rstrip()+'\n'

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['build','check','query'])
    parser.add_argument('words',nargs='*')
    args=parser.parse_args()
    # A source checkout contains only the reviewed snapshot. Rebuilding or
    # checking the training evidence always needs the full local archive.
    if args.command=='query' and not (LAB/'verified.json').exists():
        kb=get(STORE/'knowledge.json')
        if kb.get('live') is not False or kb.get('sourceHash')!=checksum(STORE/'sources.json'):
            raise SystemExit('知识库快照与来源索引不一致，请恢复同一提交中的两份文件。')
    else:
        kb=build()
    if args.command=='query':
        if not args.words:parser.error('请提供流派、干员或训练场景')
        query=[s.casefold() for s in args.words]
        phrase=' '.join(query)
        tags=set(re.findall(r'[\u4e00-\u9fffa-zA-Z0-9]{2,}', ' '.join(f['topic'] for f in kb['facts'])))
        for s in kb['styles']:
            tags.update([s['name'],*s['core'],*s['aliases']])
        tags.update(['多人','单人','保血','买牌','升本','替换','倒转','云迹','星源','N20','实机','100','328'])
        query.extend(t.casefold() for t in sorted(tags) if len(t)>1 and t.casefold() in phrase)
        if '多人' in phrase:query.append('多人不可用')
        count=0
        for group in ('facts','updates','lessons','styles'):
            def rank(r):
                text=json.dumps(r,ensure_ascii=False).casefold()
                return sum(len(q) for q in set(query) if q in text)
            hits=sorted((r for r in kb[group] if rank(r)),key=rank,reverse=True)
            for r in hits[:4]:print(json.dumps(r,ensure_ascii=False));count+=1
        if not count:print('暂无核实规则。可检索 training/skills/SOURCES.md 补充候选。')
        return
    for name,text in (('knowledge.json',json.dumps(kb,ensure_ascii=False,indent=2)+'\n'),('KNOWLEDGE.md',markdown(kb))):
        file=STORE/name
        if args.command=='build':
            temp=file.with_suffix('.tmp')
            temp.write_bytes(text.encode('utf8'));temp.replace(file)
        elif file.read_bytes()!=text.encode('utf8'):raise SystemExit('知识库需更新 '+name)
    print({k:len(kb[k]) for k in ('facts','lessons','updates','styles')})
if __name__=='__main__':main()
