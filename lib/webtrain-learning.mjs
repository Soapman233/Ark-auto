import assert from 'node:assert/strict';
import {branches} from './webtrain-plan.mjs';
import {metrics,outcome11,label} from './eleven-metrics.mjs';
import {rankScore,checkHoldout,validateRanker} from './bond-ranker.mjs';
import {features,choose} from './eleven-control.mjs';
import {stackGoal as goal} from '../web/bond-levels.js';

export const empty=()=>({format:'silver-eleven-v1',nets:{},thresholds:{},sources:{}});
const byArm=f=>Object.fromEntries(branches.map(p=>[p,f(p)]));
export const rule=p=>'silver-eleven-v1-'+p;

// A bounded rolling buffer per arm. Evict from the largest target bucket
// first, so rare lineups remain available even after a long common streak.
export class Replay {
  constructor(limit){
    this.limit=limit;
    this.data=byArm(()=>new Map());
    this.total=byArm(()=>0);
    this.coverage={};
    this.size=byArm(()=>0);
  }
  add(row){
    for(const [p,sample] of Object.entries(row.examples)){
      const target=row.events[p].state.target;
      const groups=this.data[p];
      if(!groups.has(target))groups.set(target,[]);
      groups.get(target).push(sample);
      this.coverage[target]=(this.coverage[target]??0)+1;
      this.total[p]++;
      if(++this.size[p]>this.limit){
        const largest=[...groups.values()].reduce((a,b)=>a.length>=b.length?a:b);
        largest.shift();
        this.size[p]--;
      }
    }
  }
  dataset(minTrain){
    const datasets={};
    for(const p of branches){
      if(this.size[p]<minTrain)continue;
      const rows=[...this.data[p].values()].flat().sort((a,b)=>a.seed-b.seed);
      const seeds=rows.map(r=>r.seed);
      assert.equal(new Set(seeds).size,rows.length,'同一分支出现重复训练种子');
      datasets[p]={seeds,rows,features:features[p],rule:rule(p),goal};
    }
    return datasets;
  }
}

export function compact(pair,train){
  const {base}=pair.results,events=base.points.eleven,out={},examples={};
  for(const [p,q] of Object.entries(pair.results)){
    const g=q.alternative;
    out[p]=outcome11(g);
    if(p==='base'||!train)continue;
    const {x,target}=events[p].state;
    examples[p]={seed:pair.seed,x,baseline:label(base.alternative,target),alternative:label(g,target)};
  }
  if(pair.original)out.alpha=outcome11(pair.original);
  return {seed:pair.seed,bans:base.alternative.bans,events,out,examples,games:Object.keys(out).length};
}
export function checkModel(m,excluded){
  for(const [p,net] of Object.entries(m.nets)){
    validateRanker(net,features[p]);
    checkHoldout(net,excluded,rule(p),goal);
    assert.ok(Number.isFinite(m.thresholds[p]));
  }
}
export function propose(nets,datasets,champion,cycle){
  const candidate=structuredClone(champion);
  for(const [p,net] of Object.entries(nets)){
    validateRanker(net,features[p]);
    assert.deepEqual(net.training.sourceSeeds,datasets[p].seeds);
    const values=datasets[p].rows.map(r=>({score:rankScore(net,r.x),a:r.baseline,b:r.alternative}));
    let best=null;
    for(const limit of [0,.1,.25,.5,1,1.5,2,3,4]){
      let score=0,n=0,loss=0;
      for(const v of values){
        if(v.score<=limit)continue;
        const {a,b}=v;n++;
        if(a.win&&!b.win||a.hiddenCleared&&!b.hiddenCleared||a.courtCap&&!b.courtCap||a.capped>b.capped)loss++;
        if(!b.hiddenCleared)continue;
        const value=o=>o.hiddenCleared?4*o.high+2*o.otherHigh+2*Number(o.target>500)+
          Number(o.target>=200)+o.target/501+Number(p==='pallas'&&o.doublePallas&&o.target>=200):0;
        score+=value(b)-value(a);
      }
      if(!loss&&n&&score>0&&(!best||score>best.score||score===best.score&&n<best.n))best={score,n,limit};
    }
    candidate.nets[p]=net;
    candidate.thresholds[p]=best?.limit??1;
    candidate.sources[p]=cycle;
  }
  return candidate;
}

export function playPolicy(rows,policy){
  return rows.map(r=>{
    const p=choose(policy,r.events);
    const chosen=r.out[p??'base'];
    assert.ok(chosen,'缺少对应的分支复盘');
    return {seed:r.seed,plan:p,chosen};
  });
}
export function stats(rows,k='chosen'){
  return metrics(rows,k);
}
// Evaluate on untouched openings. Protect each clear and each existing cap.
// Progress towards 400 is informative, not a veto on a true 501+ improvement.
export function gate(rows,old,next,arm){
  let protectedLosses=0,changed=0,positive=0,net=0,mid=0,double=0;
  const before=stats(old),after=stats(next);
  for(const [i,r] of rows.entries()){
    const a=old[i].chosen,b=next[i].chosen;
    if(a.win&&!b.win||a.hidden&&!b.hidden||a.hidden&&(
      a.effective&&a.skill===999&&(!b.effective||b.skill!==999)||
      a.high.some(t=>a.bonds[t]===999&&b.bonds[t]!==999)))protectedLosses++;
    if(old[i].plan===next[i].plan||!b.hidden||!a.hidden)continue;
    changed++;
    const target=r.events[arm]?.state.target;
    assert.ok(target);
    const u=a.bonds[target]??0,v=b.bonds[target]??0;
    mid+=Number(v>=200)-Number(u>=200);
    positive+=Number(v-u>=20);
    net+=v-u;
    if(arm==='pallas')double+=Number(!!b.pallas&&v>=200)-Number(!!a.pallas&&u>=200);
  }
  const safe=!protectedLosses&&['doubleHigh','other','multi','courtHigh','courtCap','capped'].every(k=>after[k]>=before[k]);
  const hardGain=['hidden','doubleHigh','other','multi','courtCap','capped'].some(k=>after[k]>before[k]);
  const accept=safe&&(hardGain||positive>=2&&net>=100&&mid>=0&&(mid>0||double>0));
  return {accept,safe,protectedLosses,changed,positive,net,mid,double,high:after.doubleHigh-before.doubleHigh};
}
export function validateBatch(rows,previous,candidate,cycle){
  const champion=structuredClone(previous),checks={},selected=[];
  const trained=branches.filter(p=>candidate.sources[p]===cycle);
  const opportunities=byArm(p=>rows.filter(r=>r.events[p]).length);
  let before=playPolicy(rows,champion);
  for(const p of trained){
    const next=structuredClone(champion);
    for(const k of ['sources','thresholds','nets'])next[k][p]=candidate[k][p];
    const outcomes=playPolicy(rows,next);
    const check=gate(rows,before,outcomes,p);
    checks[p]=check;
    if(check.accept){
      Object.assign(champion,next);
      selected.push(p);before=outcomes;
    }
  }
  const result={cycle,validSeeds:rows.length,selected,trained,opportunities,checks,
    base:stats(rows.map(r=>({chosen:r.out.base}))),candidate:stats(playPolicy(rows,candidate)),champion:stats(before)};
  return {champion,result};
}