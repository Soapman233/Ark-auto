// Generate full branches separately from fitting. Do not rank or filter games
// by outcome. The two lists are fixed before the first match is played.
import assert from 'node:assert/strict';
import {existsSync,mkdirSync,readFileSync,writeFileSync,renameSync} from 'node:fs';
import {runBatch,config,goal as oldGoal} from '../lib/alpha-batch.mjs';
import {version} from '../lib/study.mjs';
import {eligibleOpenings} from '../lib/silver-openings.mjs';
import {checkHoldout} from '../lib/bond-ranker.mjs';
import {reviewFeatures} from '../lib/silver-review.mjs';

const root=new URL('../runs/bond-training/',import.meta.url);
assert.ok(process.argv.length===2||(process.argv.length===3&&['--fifth','--sixth'].includes(process.argv[2])));
const fifth=process.argv[2]==='--fifth';
const sixth=process.argv[2]==='--sixth';
const dest=new URL(sixth?'court-06/holdout/':fifth?'court-05/holdout/':'court-04/holdout/',root);
const file=id=>new URL(id+'.json',dest);
const read=f=>JSON.parse(readFileSync(f,'utf8'));
const save=(id,val)=>{
  writeFileSync(file(id+'.tmp'),JSON.stringify(val));
  renameSync(file(id+'.tmp'),file(id));
};
const tempo=read(new URL('tempo-01/confirm/candidate.json',root));
const consecutive=Array.from({length:64},(_,i)=>(sixth?83101:fifth?81101:79101)+i);
const first=sixth?84101:fifth?82101:80101,eligible=await eligibleOpenings(first,96);
const seeds=[...consecutive,...eligible];
assert.equal(new Set(seeds).size,seeds.length);
checkHoldout(tempo,seeds,'N20-level4-v1',oldGoal);
if(fifth||sixth){
  const dir=sixth?'court-05':'court-04';
  const prior=read(new URL(dir+'/selected.json',root));
  const excluded=new Set([...prior.train,...prior.valid,...read(new URL(dir+'/holdout/config.json',root)).seeds]);
  assert.ok(seeds.every(s=>!excluded.has(s)));
}
const spec={rule:'silver-review-v1',config,version,tempo,seeds,consecutive,first,eligible,reviewFeatures};
mkdirSync(dest,{recursive:true});
if(existsSync(file('config')))assert.deepEqual(read(file('config')),spec);
else save('config',spec);
const pending=seeds.filter(s=>!existsSync(file(s)));
if(pending.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),pending,8,p=>{
  assert.equal(p.changed,!!p.decision);
  if(eligible.includes(p.seed))assert.ok(!p.baseline.bans.some(n=>['萨尔贡','奇迹','谢拉格'].includes(n)));
  const end=p.decision?p.decision.round-1:p.baseline.rounds.length;
  assert.deepEqual(p.baseline.rounds.slice(0,end),p.alternative.rounds.slice(0,end));
  save(p.seed,p);
},{court:true,includeOffers:true,tempo,retain:true,paired:true,reviewMode:'probe'});
for(const seed of seeds)assert.equal(read(file(seed)).seed,seed);
console.log('两组对照完成',consecutive.length,eligible.length);
