// Freeze one switch threshold on a validation split. Only opening features
// are available to the switch. Full trajectories are used for scoring.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {readBranches,shouldChange} from '../lib/bond-evaluation.mjs';
import {stackGoal} from '../web/bond-levels.js';

import {outcome,describe} from '../lib/silver-results.mjs';

const thresholds=[0,0.1,0.25,0.5];

function choose(candidates,baseline){
  return candidates.filter(c=>c.changes>0 && c.wins>=baseline.wins &&
    c.hidden>=baseline.hidden && c.high>=baseline.high)
    .sort((a,b)=>b.effectiveHiddenCapped-a.effectiveHiddenCapped ||
      b.effectiveHiddenHigh-a.effectiveHiddenHigh || b.hiddenHigh-a.hiddenHigh ||
      b.effectiveHidden-a.effectiveHidden || b.meanPeak-a.meanPeak || b.threshold-a.threshold)[0];
}

function comparisonCSV(pairs,chosen,threshold) {
  const fields=['主线通过','进入隐藏','隐藏通过','高层通关','双通高层','总层','最高盟约','最高层',
    '低层种数','中层种数','高层种数（含满层）','满层种数','灵巧','银灰成型回合数',
    '成型且身后灵巧实加回合数','成型时身后灵巧实加层数','仅成型','双通有效成型','双通有效灵巧高层','双通有效灵巧满层'];
  const values=r=>[+r.wins,+r.reached,+r.hidden,+r.high,+r.hiddenHigh,r.total,r.names,r.p.peak,
    r.p.low,r.p.mid,r.p.high,r.p.capped,r.skill,r.silverRounds,r.effectiveRounds,r.rear,
    +r.silverOnly,+r.effectiveHidden,+r.effectiveHiddenHigh,+r.effectiveHiddenCapped];
  const rows=[['种子','决策回合','模型预测收益差','模型改选',
    ...['基线','全部改选','模型选择'].flatMap(s=>fields.map(f=>s+f))]];
  for(const [i,p] of pairs.entries()){
    rows.push([p.seed,p.decision?.round,p.score,+shouldChange(p,threshold),
      ...values(p.baseline),...values(p.alternative),...values(chosen[i])]);
  }
  const quote=v=>typeof v==='string'?'"'+v.replaceAll('"','""')+'"':v;
  return '\uFEFF'+rows.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n';
}

const [mode,input,dir,output,...extra]=process.argv.slice(2);
if(!input || !dir || extra.length || !['select','test'].includes(mode) ||
  (mode==='select' ? !output || resolve(input)===resolve(output) : output!==undefined)) {
  throw Error('用法 select model.json validDir selected.json 或 test selected.json testDir');
}
const model=JSON.parse(readFileSync(input,'utf8'));
if(mode==='select')assert.ok(!model.selection,'模型已选型');
else{
  assert.ok(thresholds.includes(model.selection?.threshold),'请先使用选型集固定阈值');
  const {candidates,baseline,threshold,diagnosticOnly}=model.selection;
  assert.deepEqual(candidates.map(c=>c.threshold),thresholds,'候选阈值发生变化');
  const best=choose(candidates,baseline);
  assert.equal(threshold,best?.threshold??thresholds.at(-1),'选型后的阈值发生变化');
  assert.equal(diagnosticOnly,!best,'选型后的诊断标记发生变化');
}
const {cfg,pairs:raw}=readBranches(dir,model);
assert.ok(!cfg.parent && cfg.rule.startsWith('silver-conditional-v3-'),'需要独立的银灰四合院转阵对照数据');
assert.deepEqual(cfg.goal,stackGoal,'对照目标与单项层数分档不符');
assert.deepEqual(model.training.goal,stackGoal,'训练目标与单项层数分档不符');
const pairs=raw.map(p=>{
  const baseline=outcome(p.baseline),alternative=outcome(p.alternative);
  if(!p.decision)assert.deepEqual(alternative,baseline,'未改选对局的统计不一致');
  return {seed:p.seed,decision:p.decision,score:p.score,baseline,alternative};
});
const original=pairs.map(p=>p.baseline);
const baseline=describe(original,original);
const always=describe(pairs.map(p=>p.alternative),original);
const decisions=pairs.filter(p=>p.decision).length;
const select=threshold=>pairs.map(p=>shouldChange(p,threshold)?p.alternative:p.baseline);
const changes=threshold=>pairs.filter(p=>shouldChange(p,threshold)).length;
const columns=['games','changes','wins','hidden','high','hiddenHigh','silver','effective',
  'effectiveHiddenHigh','effectiveHiddenCapped','bestSkill','bestPeak'];

if(mode==='select'){
  const candidates=thresholds.map(threshold=>({threshold,changes:changes(threshold),
    ...describe(select(threshold),original)}));
  const best=choose(candidates,baseline);
  const threshold=best?.threshold??thresholds.at(-1);
  model.selection={threshold,diagnosticOnly:!best,seeds:cfg.seeds,baseline,candidates};
  writeFileSync(output,JSON.stringify(model,null,2));
  console.table({baseline,always,...Object.fromEntries(candidates.map(c=>[String(c.threshold),c]))},columns);
  console.log('固定阈值',threshold,best?'通过选型约束':'无可行候选，仅供诊断');
}else{
  const {threshold,diagnosticOnly}=model.selection;
  const chosen=select(threshold);
  const learned=describe(chosen,original);
  const summary={rule:cfg.rule,goal:cfg.goal,seeds:cfg.seeds,threshold,diagnosticOnly,
    decisions,changes:changes(threshold),baseline,always,learned,model};
  writeFileSync(join(dir,'evaluation.csv'),comparisonCSV(pairs,chosen,threshold));
  writeFileSync(join(dir,'evaluation.json'),JSON.stringify(summary,null,2));
  console.table({baseline,always,learned},columns);
  console.log('固定阈值',threshold,'可改选开局',decisions,'实际改选',summary.changes,
    diagnosticOnly?'仅供诊断':'通过选型约束');
}
