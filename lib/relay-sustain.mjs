import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {features,threshold} from './relay-sequence.mjs';
import {validateRanker} from './bond-ranker.mjs';
import {utility} from './relay-fit.mjs';

// Require three consecutive prep endpoints and two actual increases. This is
// an association with the target bond, not credit for a particular trigger.
export function chains(row){
  return row.changes.filter(c=>c.afterClear).map(c=>{
    const i=row.rounds.findIndex(r=>r.r===c.r);
    const path=[];
    for(let j=0;i>=0&&i+j<row.rounds.length;j++){
      const r=row.rounds[i+j];
      if(r.r!==c.r+j||!r.uid.includes(c.uid)||!r.active||j&&r.target<=path.at(-1))break;
      path.push(r.target);
    }
    return {uid:c.uid,name:c.name,r:c.r,path,sustained:path.length>=3};
  });
}
export function sustained(row){
  return chains(row).some(c=>c.sustained);
}
export function advantage(base,full){
  const delta=utility(full)-utility(base);
  if(base.both!==full.both||base.win!==full.win)return delta;
  if(base.alive!==full.alive)return full.alive?5:-5;
  const chain=chains(full)[0];
  const possession=chain?.sustained?1.5:chain?.path.length>=2?.25:chain?-.25:0;
  const layer=Math.max(-1,Math.min(1,(full.target-base.target)/100));
  // Both policies can lose to the same wave. Still distinguish sustained
  // supply from a swap that was immediately undone, without rewarding a wipe.
  return delta+(full.both?1:.35)*(possession+layer);
}
export function fitSustain(train){
  const seeds=train.map(t=>t.seed),rows=[];
  assert.equal(new Set(seeds).size,seeds.length);
  for(const {phase,seed,out:{base,full}} of train){
    assert.equal(phase,'train');
    if(full.first)rows.push({seed,x:full.first.x,delta:advantage(base,full)});
  }
  assert.ok(rows.length>=12,'可训练的干预样本不足');
  const f=s=>fileURLToPath(new URL('../'+s,import.meta.url));
  const res=spawnSync(f('.runtime/training-cuda/Scripts/python.exe'),['-B','-X','utf8',f('tools/train_relay.py')],
    {input:JSON.stringify({features,rule:'relay-sequence-v1',rows,seeds}),encoding:'utf8',timeout:120000,windowsHide:true});
  if(res.error)throw res.error;
  assert.equal(res.status,0,res.stderr.slice(-500));
  const net=validateRanker(JSON.parse(res.stdout),features);
  assert.equal(net.training.device,'cuda');
  assert.deepEqual(net.training.seeds,rows.map(r=>r.seed));
  return {...net,mode:'window',threshold,objective:'coop-two-increases-v1',
    positive:rows.filter(r=>r.delta>0).length,negative:rows.filter(r=>r.delta<0).length};
}
