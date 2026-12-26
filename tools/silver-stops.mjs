// Replay just the branches that actually have a second decision.
import assert from 'node:assert/strict';
import {existsSync,mkdirSync,readFileSync,writeFileSync,renameSync} from 'node:fs';
import {runBatch} from '../lib/alpha-batch.mjs';
import {reviewFeatures} from '../lib/silver-review.mjs';

const root=new URL('../runs/bond-training/',import.meta.url);
const file=k=>new URL(k+'.json',root);
const read=k=>JSON.parse(readFileSync(file(k),'utf8'));
const save=(k,v)=>{
  writeFileSync(file(k+'.tmp'),JSON.stringify(v));
  renameSync(file(k+'.tmp'),file(k));
};
const prior='court-03/retain/',dest='court-04/stop/';
const tempo=read(prior+'train/config').tempo;
const source=new Map();
for(const group of ['train','valid','paired','recovery','eligible']){
  const cfg=read(prior+group+'/config');
  assert.deepEqual(cfg.tempo,tempo);
  assert.equal(cfg.model,null);
  for(const seed of cfg.seeds){
    const p=read(prior+group+'/'+seed);
    if(!p.decision||p.decision.round>9)continue;
    if(p.actions[10]?.mode!=='build'){
      // With the old stage rule these runs also did nothing after R9.
      assert.ok(Object.entries(p.actions).every(([r,t])=>r<10||!t.mode||t.mode==='base'));
      continue;
    }
    assert.ok(!source.has(seed));
    source.set(seed,p);
  }
}
const spec={seeds:[...source.keys()],tempo,features:reviewFeatures,rule:'silver-stop-v1'};
mkdirSync(new URL(dest,root),{recursive:true});
if(existsSync(file(dest+'config')))assert.deepEqual(read(dest+'config'),spec);
else save(dest+'config',spec);
function check(p){
  const full=source.get(p.seed);
  assert.deepEqual(p.decision,full.decision);
  assert.ok(p.review.eligible&&!p.changed);
  for(const key of ['rounds','court'])assert.deepEqual(p.alternative[key].slice(0,9),full.alternative[key].slice(0,9));
  for(let r=1;r<=9;r++){
    assert.deepEqual(p.actions[r],full.actions[r]);
    assert.deepEqual(p.alternative.gains[r],full.alternative.gains[r]);
  }
}
const pending=spec.seeds.filter(s=>!existsSync(file(dest+s)));
if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,8,p=>{
  check(p);
  save(dest+p.seed,p);
},{tempo,retain:true,court:true,includeOffers:true,reviewMode:'stop'});
for(const s of spec.seeds)check(read(dest+s));
console.log('第 9 回合前缀一致',spec.seeds.length,'本次模拟',pending.length);
