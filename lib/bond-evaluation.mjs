import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {checkHoldout,rankScore,validateRanker} from './bond-ranker.mjs';

export const guardRule = parent => 'N20-guard13-v1-'+
  createHash('sha256').update(JSON.stringify(parent)).digest('hex');

// The input is a single decision before either continuation. Row order,
// scores and outcomes are never used to decide what openings to include.
export function readBranches(dir,model) {
  const json=file=>JSON.parse(readFileSync(join(dir,file),'utf8'));
  const cfg=json('config.json');
  const {rule,features,goal,seeds,parent}=cfg;
  assert.equal(cfg.model,null,'需要未经筛选的完整对照数据');
  assert.ok(seeds.length>0 && new Set(seeds).size===seeds.length,'开局缺失或重复');
  if(parent) assert.equal(rule,guardRule(parent),'升本基线不一致');
  validateRanker(model,features);
  checkHoldout(model,seeds,rule,goal);
  const pairs=seeds.map(seed=>{
    const row=json(seed+'.json');
    assert.equal(row.seed,seed);
    assert.equal(row.baseline.seed,seed);
    assert.equal(row.alternative.seed,seed);
    assert.equal(row.changed,!!row.decision,'缺少替代动作对照');
    if(parent) assert.equal(row.reused,!row.changed,'轨迹复用标记不符');
    if(!row.decision) {
      assert.deepEqual(row.baseline.rounds,row.alternative.rounds);
      for(const key of ['win','hiddenCleared','total']) assert.equal(row.baseline[key],row.alternative[key]);
    } else {
      const prior=row.decision.round-1;
      assert.ok(Number.isInteger(prior) && prior>=0 && prior<row.baseline.rounds.length && prior<row.alternative.rounds.length);
      assert.deepEqual(row.baseline.rounds.slice(0,prior),row.alternative.rounds.slice(0,prior));
    }
    const score=row.decision ? rankScore(model,row.decision.x) : null;
    return {...row,score};
  });
  return {cfg,pairs};
}

export function shouldChange(pair,threshold) {
  return pair.score!==null && pair.score>threshold;
}
