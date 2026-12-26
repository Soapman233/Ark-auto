// This module is downstream of training. Only frozen models may be evaluated.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {benchmark,protocol,get,put,has,freeze,arms} from '../lib/eleven-store.mjs';
import {sampleBatch} from '../lib/seven-pool.mjs';
import {options8,get as eight} from '../lib/eight-archive.mjs';
import {choose,features} from '../lib/eleven-control.mjs';
import {validateRanker,checkHoldout} from '../lib/bond-ranker.mjs';
import {outcome11,plateau} from '../lib/eleven-metrics.mjs';
import {duel} from '../lib/eleven-match.mjs';
import {verify11} from '../lib/eleven-sample.mjs';
import {openingAvailability} from '../lib/silver-openings.mjs';
const model=get('policy'),history=get('history');
assert.ok(plateau(history,protocol));
assert.equal(model.rounds,history.length);
assert.equal(new Set([...benchmark,...model.development]).size,benchmark.length+model.development.length);
const last=get('cycles/'+model.rounds+'/candidate');
for(const policy of [last,model])for(const [p,n] of Object.entries(policy.nets)){
  validateRanker(n,features[p]);
  checkHoldout(n,benchmark,'silver-eleven-v1-'+p,protocol.goal);
}
if(!has('reference-check')){
  const result=spawnSync(process.execPath,[fileURLToPath(new URL('eleven-verify.mjs',import.meta.url))],
    {windowsHide:true,stdio:'inherit'});
  assert.equal(result.status,0);
}
assert.ok(get('reference-check').identical);
const reference=get('alpha/config'),cfg=get('duel/config');
assert.deepEqual(reference.seeds,benchmark);
assert.deepEqual(cfg.jobs.map(j=>j.seed),benchmark);
assert.deepEqual(cfg.options.eleven.model,model);
assert.equal(reference.version,cfg.version);
assert.equal(cfg.fast,false);
assert.equal(cfg.options.branchCache,false);
const choices=new Map(),jobs=[];
for(const j of cfg.jobs){
  const pair=get('duel/'+j.seed);
  verify11(j,pair,model);
  const base=pair.results.base??pair.results.model;
  const events=base.points.eleven;
  const retained=choose(model,events),latest=choose(last,events);
  const branch=Object.values(pair.results.model.points.eleven).find(e=>e.plan)?.plan??null;
  assert.equal(retained,branch);
  choices.set(j.seed,{retained,latest});
  if(latest&&latest!==retained)jobs.push({seed:j.seed,plans:['model']});
}
const options={...options8(eight('policy'),false),eleven:{model:last}};
const file=s=>'challenger/'+s;
freeze(file('config'),{jobs,options,fast:false});
function check(j,q){
  const ref=get('duel/'+j.seed).results,base=ref.base??ref.model;
  verify11(j,{seed:q.seed,results:{base,model:q.results.model}},last);
  assert.equal(choose(last,base.points.eleven),
    Object.values(q.results.model.points.eleven).find(e=>e.plan).plan);
}
const pending=jobs.filter(j=>!has(file(j.seed)));
if(pending.length){
  console.log('additional candidate replays',pending.length);
  const start=performance.now();
  const stats=await sampleBatch(new URL('silver-conditional.mjs',import.meta.url),pending,12,(q,i)=>{
    check(pending[i],q);put(file(q.seed),q);
  },options,{services:2,fast:false});
  put(file('time-'+pending.length),{seconds:(performance.now()-start)/1000,games:pending.length,stats});
}
for(const j of jobs)check(j,get(file(j.seed)));
const pools=await openingAvailability(benchmark);
const rows=pools.map(({seed,bans,unavailable,missing})=>{
  const {retained,latest}=choices.get(seed);
  const result=get('duel/'+seed).results,base=get('alpha/'+seed);
  const trunk=(result.base??result.model).alternative;
  const stored=latest&&latest!==retained?'challenger':'duel';
  const latestGame=!latest?trunk:get(stored+'/'+seed).results.model.alternative;
  for(const g of [base,trunk,latestGame,result.model.alternative]){
    assert.equal(g.seed,seed);assert.deepEqual(g.bans,bans);
    assert.equal(g.modelStats.modeId,'mode_single_20');
    assert.equal(g.modelStats.version,'0.3.1');
    assert.equal(g.modelStats.placement,'0.2.0');
    assert.equal(g.modelStats.actionFailures,0);
    assert.deepEqual(g.modelStats.placementFallbacks,[]);
    assert.equal(g.actual,base.actual);
  }
  return {seed,bans,unavailable,missing,plan:latest,retained,file:stored,
    base:outcome11(base),trunk:outcome11(trunk),chosen:outcome11(latestGame),stable:outcome11(result.model.alternative)};
});
assert.deepEqual(rows.map(r=>r.seed),benchmark);
const sets={all:rows,eligible:rows.filter(r=>!r.missing.length),restricted:rows.filter(r=>r.missing.length),
  noCore:rows.filter(r=>r.unavailable.includes('莱塔尼亚')),selected:rows.filter(r=>r.plan)};
const compare=(a,b)=>Object.fromEntries(Object.entries(sets).map(([k,all])=>[k,duel(all.map(r=>({
  seed:r.seed,base:r[a],chosen:r[b]})))]));
const summary={originalVsLatest:compare('base','chosen'),originalVsStable:compare('base','stable'),
  trunkVsLatest:compare('trunk','chosen'),originalVsTrunk:compare('base','trunk')};
const byArm=Object.fromEntries(arms.map(p=>[p,duel(rows.filter(r=>r.plan===p).map(r=>({...r,base:r.trunk})))]));
put('benchmark',{rows,rounds:model.rounds,sources:model.sources});
put('comparison',{summary,byArm,selected:jobs.length});
for(const [key,o] of Object.entries(summary)){
  const {base:a,chosen:b,tests}=o.all;
  console.log(key,'clears',a.hidden,b.hidden,'high',a.doubleHigh,b.doubleHigh,
    'outside',a.other,b.other,'multi',a.multi,b.multi,'p',tests.high.exact);
}