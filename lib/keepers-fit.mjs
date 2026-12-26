import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {features,threshold} from './relay-sequence.mjs';
import {styles,specialist} from './keepers.mjs';
import {validateRanker} from './bond-ranker.mjs';
import {compareRelay,metrics} from './relay-fit.mjs';

// The net learns the within-opening change. Extra purchases or a larger
// hand never earn credit by themselves. A lost clear outweighs formation.
export function quality(v){
  if(!v.win)return -24+v.passed*.02;
  if(!v.both)return -12;
  const x=metrics(v),last=v.rounds.at(-1);
  return 4*x.formedBoth+2*x.targetHigh+x.high+1.5*x.cap+v.target/400+
    .12*Math.min(4,v.formedRounds)+.15*Math.min(3,last.count)-.015*Math.min(30,x.actions);
}

export function fitKeepers(train){
  const seeds=train.map(r=>r.seed),rows=[];
  assert.equal(new Set(seeds).size,seeds.length);
  for(const {phase,id,seed,out:{base,full}} of train){
    assert.ok(phase==='train'&&styles.includes(id));
    if(full.first)rows.push({seed,x:full.first.x,delta:quality(full)-quality(base)});
  }
  for(const id of styles)assert.ok(train.filter(r=>r.id===id&&r.out.full.first).length>=12);
  const path=f=>fileURLToPath(new URL('../'+f,import.meta.url));
  const ret=spawnSync(path('.runtime/training-cuda/Scripts/python.exe'),['-B','-X','utf8',path('tools/train_relay.py')],
    {input:JSON.stringify({features,rule:'relay-sequence-v1',rows,seeds}),encoding:'utf8',timeout:120000,windowsHide:true});
  if(ret.error)throw ret.error;
  assert.equal(ret.status,0,ret.stderr.slice(-800));
  const net=validateRanker(JSON.parse(ret.stdout),features);
  assert.equal(net.training.device,'cuda');
  assert.deepEqual(net.training.seeds,rows.map(r=>r.seed));
  assert.deepEqual(net.training.sourceSeeds,seeds);
  return {...net,specialist,supportedStyles:styles,threshold,deployed:false,
    positive:rows.filter(r=>r.delta>0).length,negative:rows.filter(r=>r.delta<0).length};
}

function stats(rows,key){
  const runs=rows.map(r=>r.out[key]);
  const total=f=>runs.reduce((sum,v)=>sum+f(v),0);
  return {lastSold:total(v=>v.drops.filter(d=>d.kind==='sell').length),
    lastBenched:total(v=>v.drops.filter(d=>d.kind==='bench').length),
    inHandOrOnBoard:total(v=>+v.rounds.some(t=>t.held.length===4)),
    allDeployed:total(v=>+v.rounds.some(t=>t.members.length===4)),
    fullSwaps:total(v=>v.counters.pairs),layoutMoves:total(v=>v.counters.layout),
    carriedPairs:total(v=>v.changes.filter(c=>c.afterClear&&
      [c.r,c.r+1].every(r=>v.rounds.some(t=>t.r===r&&t.uid.includes(c.uid)))).length),
    lostSeeds:rows.filter(r=>r.out.base.both&&!r.out[key].both).map(r=>r.seed),
    gainedSeeds:rows.filter(r=>!r.out.base.both&&r.out[key].both).map(r=>r.seed)};
}

export function checkStyles(result,train,valid,model){
  result.specialist=specialist;
  result.audit={};
  for(const id of styles){
    const rows=valid.filter(r=>r.id===id);
    assert.ok(rows.length);
    const {pass}=compareRelay(rows,model);
    const audit={pass,samples:train.filter(r=>r.id===id&&r.out.full.first).length};
    for(const key of ['base','full','learned'])audit[key]=stats(rows,key);
    result.audit[id]=audit;
    result.pass&&=pass;
  }
}
