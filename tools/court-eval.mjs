// Select on one set of paired trajectories and replay a frozen cutoff on another.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {readBranches,shouldChange} from '../lib/bond-evaluation.mjs';
import {stackGoal,stackLevel,stackProfile} from '../web/bond-levels.js';
import {courtImpact} from '../lib/court-outcome.mjs';

const thresholds=[0,0.1,0.25];

function outcome(row) {
  const bonds=row.rounds.at(-1)?.bonds ?? {};
  const profile=stackProfile(bonds);
  const names=Object.entries(bonds).filter(([name,n])=>n===profile.peak && stackLevel(name,n))
    .map(([name])=>name).join('、');
  return {...profile,names,impact:courtImpact(row),seed:row.seed,win:row.win,hidden:row.hiddenCleared,
    reached:row.hiddenReached,full:row.court?.some(c=>c.full) ?? false,total:row.total};
}

function describe(rows,baseline) {
  const winners=rows.filter(r=>r.win);
  const peaks=winners.map(r=>r.peak).sort((a,b)=>a-b);
  const wins=peaks.length, mid=Math.floor(wins/2);
  const bestPeak=peaks.at(-1) ?? null;
  const stats={
    games:rows.length,wins,hidden:rows.filter(r=>r.hidden).length,reached:rows.filter(r=>r.reached).length,
    high:winners.filter(r=>r.high>0).length,multiHigh:winners.filter(r=>r.high>=2).length,
    capped:winners.filter(r=>r.capped>0).length,multiCapped:winners.filter(r=>r.capped>=2).length,
    fourCapped:winners.filter(r=>r.capped>=4).length,
    bestPeak,medianPeak:wins ? (peaks[mid]+peaks[Math.floor((wins-1)/2)])/2 : null,
    meanPeak:wins ? peaks.reduce((sum,n)=>sum+n,0)/wins : null,
    bestSeed:winners.find(r=>r.peak===bestPeak)?.seed ?? null,
    full:rows.filter(r=>r.full).length,fullCapped:winners.filter(r=>r.full && r.capped>0).length
  };
  for(const key of ['high','capped']) {
    const passes=r=>r.win && r[key]>0;
    stats[key+'Gained']=rows.filter((r,i)=>passes(r) && !passes(baseline[i])).length;
    stats[key+'Lost']=rows.filter((r,i)=>!passes(r) && passes(baseline[i])).length;
  }
  return stats;
}

// A winning game is assigned to just one band by its highest eligible bond.
// Capped is a subset of high. A board with no stackable bonds is unclassified.
function bands(rows) {
  const result={low:0,mid:0,high:0,capped:0,unclassified:0};
  for(const r of rows) {
    if(!r.win) continue;
    result[r.high?'high':r.mid?'mid':r.low?'low':'unclassified']++;
    if(r.capped) result.capped++;
  }
  return result;
}

function choose(candidates,baseline) {
  return candidates.filter(c=>c.changes>0 && c.wins>=baseline.wins && c.hidden>=baseline.hidden)
    .sort((a,b)=>b.capped-a.capped || b.high-a.high || b.multiHigh-a.multiHigh ||
      b.meanPeak-a.meanPeak || b.threshold-a.threshold)[0];
}

function contributions(rows) {
  const confirmed=rows.filter(r=>r.impact.rounds>0);
  const wins=confirmed.filter(r=>r.win);
  return {confirmed:confirmed.length,wins:wins.length,hidden:wins.filter(r=>r.hidden).length,
    high:wins.filter(r=>r.impact.high).length,capped:wins.filter(r=>r.impact.capped).length,
    best:Math.max(0,...wins.map(r=>r.impact.peak))};
}
function comparisonCSV(pairs,learned,threshold,measured) {
  const fields=['主线通过','进入隐藏','隐藏通过','曾成型','总层','最高盟约','最高层',
    '低层种数','中层种数','高层种数（含满层）','满层种数'];
  if(measured)fields.push('成型且身后加层回合数','受益盟约终局最高层');
  const result=r=>[+r.win,+!!r.reached,+!!r.hidden,+r.full,r.total,r.names,r.peak,
    r.low,r.mid,r.high,r.capped,...(measured?[r.impact.rounds,r.impact.peak]:[])];
  const csv=[['种子','决策回合','模型预测收益差','模型改选',
    ...['基线','全部改选','模型选择'].flatMap(label=>fields.map(field=>label+field))]];
  for(const [i,p] of pairs.entries()) {
    csv.push([p.seed,p.decision?.round,p.score,+shouldChange(p,threshold),
      ...result(p.baseline),...result(p.alternative),...result(learned[i])]);
  }
  const quote=v=>typeof v==='string' ? '"'+v.replaceAll('"','""')+'"' : v;
  return '\uFEFF'+csv.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n';
}

const [mode,input,dir,output,...extra]=process.argv.slice(2);
if(!input || !dir || extra.length || !['select','test'].includes(mode) ||
   (mode==='select' ? !output || resolve(input)===resolve(output) : output!==undefined)) {
  throw Error('用法：select model.json validDir selected.json 或 test selected.json testDir');
}
const model=JSON.parse(readFileSync(input,'utf8'));
if(mode==='select') assert.ok(!model.selection,'模型已选型');
else assert.ok(thresholds.includes(model.selection?.threshold),'请先使用选型集固定阈值');
const {cfg,pairs:raw}=readBranches(dir,model);
assert.ok(!cfg.parent,'请使用独立的成型对照数据');
assert.deepEqual(cfg.goal,stackGoal,'对照目标与单项层数分档不符');
assert.deepEqual(model.training.goal,stackGoal,'训练目标与单项层数分档不符');
const pairs=raw.map(p=>({...p,baseline:outcome(p.baseline),alternative:outcome(p.alternative)}));
const original=pairs.map(p=>p.baseline);
const baseline=describe(original,original);
const always=describe(pairs.map(p=>p.alternative),original);
const selected=threshold=>pairs.map(p=>shouldChange(p,threshold) ? p.alternative : p.baseline);
const changes=threshold=>pairs.filter(p=>shouldChange(p,threshold)).length;

if(mode==='select') {
  const candidates=thresholds.map(threshold=>({
    threshold,changes:changes(threshold),...describe(selected(threshold),original)
  }));
  const best=choose(candidates,baseline);
  const threshold=best?.threshold ?? thresholds.at(-1);
  model.selection={threshold,seeds:cfg.seeds,baseline,candidates};
  writeFileSync(output,JSON.stringify(model,null,2));
  console.table({baseline,always,...Object.fromEntries(candidates.map(c=>[String(c.threshold),c]))});
  console.log('固定阈值',threshold,best ? '通过选型约束' : '无可行候选，仅供诊断');
} else {
  // Only the stored validation results determine whether the cutoff was eligible.
  const {threshold,candidates,baseline:validBaseline}=model.selection;
  const best=choose(candidates,validBaseline);
  assert.equal(threshold,best?.threshold ?? thresholds.at(-1),'选型后的阈值发生变化');
  const rows=selected(threshold);
  const learned=describe(rows,original);
  const summary={rule:cfg.rule,goal:cfg.goal,seeds:cfg.seeds,threshold,diagnosticOnly:!best,
    decisions:pairs.filter(p=>p.decision).length,changes:changes(threshold),
    baseline,always,learned,byLevel:{baseline:bands(original),
      always:bands(pairs.map(p=>p.alternative)),learned:bands(rows)},model};
  const measured=cfg.rule.startsWith('court-999-rush-v2-');
  if(measured)summary.courtImpact={baseline:contributions(original),
    always:contributions(pairs.map(p=>p.alternative)),learned:contributions(rows)};
  writeFileSync(join(dir,'evaluation.csv'),comparisonCSV(pairs,rows,threshold,measured));
  writeFileSync(join(dir,'evaluation.json'),JSON.stringify(summary,null,2));
  console.log('固定阈值',threshold,'可改选开局',summary.decisions,'实际改选',summary.changes,
    best ? '' : '仅供诊断');
  console.table({baseline,always,learned});
  console.table(summary.byLevel);
}
