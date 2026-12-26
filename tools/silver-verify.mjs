// Recheck the two points where an offline comparison could silently drift:
// the placement of a complete quartet and the actual model decision in play.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runBatch} from '../lib/alpha-batch.mjs';
import {rankScore,validateRanker} from '../lib/bond-ranker.mjs';
import {features} from '../lib/silver-conditional.mjs';

const read=id=>JSON.parse(readFileSync(new URL('../runs/bond-training/court-03/retain/'+id+'.json',import.meta.url),'utf8'));
const cfg=read('train/config'),model=validateRanker(read('selected'),features);
const build=process.argv[2]==='build';
assert.ok(['build','switch'].includes(process.argv[2]),'用法 node tools/silver-verify.mjs build|switch');
assert.equal(cfg.rule,model.training.rule);
assert.deepEqual(cfg.seeds.toSorted((a,b)=>a-b),model.training.sourceSeeds);
assert.deepEqual(read('valid/config').seeds,model.selection.seeds);
const choose=p=>!!p.decision&&rankScore(model,p.decision.x)>model.selection.threshold;
const todo=new Map(),seen=new Set();
function compare(actual,expected){
  for(const key of ['rounds','court','gains','win','hiddenCleared','total'])
    assert.deepEqual(actual[key],expected[key],actual.seed+' '+key);
}
for(const stage of build?['train','valid','recovery']:['train','valid','recovery','paired','eligible']){
  const source=read(stage+'/config');
  assert.deepEqual(source.tempo,cfg.tempo);
  assert.equal(source.rule,cfg.rule);
  assert.equal(source.model,null);
  if(!build&&!['train','valid'].includes(stage)){
    const evaluation=read(stage+'/evaluation');
    assert.deepEqual(evaluation.model,model);
    assert.deepEqual(evaluation.seeds,source.seeds);
  }
  for(const seed of source.seeds){
    assert.ok(!seen.has(seed),'重复开局 '+seed);
    seen.add(seed);
    const p=read(stage+'/'+seed);
    assert.equal(p.seed,seed);
    assert.equal(p.changed,!!p.decision);
    for(const g of [p.baseline,p.alternative]){
      assert.equal(g.seed,seed);
      assert.equal(g.modelStats.actionFailures,0);
      assert.deepEqual(g.modelStats.placementFallbacks,[]);
    }
    if(build){
      if([10,11,12,13].some(r=>p.actions?.[r]?.mode==='build'&&p.actions[r].held.length===4))
        todo.set(seed,p);
    }else if(stage==='paired'){
      const q=read('recheck/'+seed);
      assert.equal(q.changed,choose(p));
      assert.deepEqual(q.decision,p.decision);
      compare(q.alternative,q.changed?p.alternative:p.baseline);
    }else if((stage==='eligible'||stage==='recovery')&&choose(p))todo.set(seed,p);
  }
}
if(!build)assert.deepEqual(read('recheck/config').model,model);
const historic=read('../../court-silver/mix-damage-2'),known=read('train/61335');
assert.ok(choose(known));
assert.deepEqual(known.alternative.rounds,historic.row.rounds);
assert.deepEqual(known.alternative.gains,historic.gains);
const seeds=[...todo.keys()];
if(seeds.length)await runBatch(new URL('silver-conditional.mjs',import.meta.url),seeds,4,p=>{
  const saved=todo.get(p.seed);
  assert.ok(p.changed);
  assert.deepEqual(p.decision,saved.decision);
  compare(p.alternative,saved.alternative);
  todo.delete(p.seed);
},{court:true,includeOffers:true,tempo:cfg.tempo,retain:true,model:build?null:model});
assert.equal(todo.size,0);
console.log({stage:process.argv[2],checked:seen.size,replayed:seeds.length,seeds});
