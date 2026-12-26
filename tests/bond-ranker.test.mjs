import {test} from 'node:test';
import assert from 'node:assert/strict';
import {checkHoldout, rankScore, validateRanker} from '../lib/bond-ranker.mjs';

const features = ['round', 'funds', 'gap'];
const model = {
  format:'bond-ranker-v1', features, training:{seeds:[23101,23102]},
  mean:[3,5,1], scale:[2,3,0.5],
  w1:[[0.4,-0.3,1],[-1,0.5,-0.75]], b1:[0.1,-0.2], w2:[1.2,-0.6], b2:0.25,
  checks:[
    {x:[3,8,1.25], score:0.6444909493544086},
    {x:[5,2,-0.25], score:-0.9764319794245149}
  ]
};

test('ranker applies feature normalization, tanh and a linear output',()=>{
  const frozen = structuredClone(model);
  assert.equal(validateRanker(model, features), model);
  assert.ok(Math.abs(rankScore(model, [1,5,1]) + 0.49799719710261847) < 1e-12);
  assert.deepEqual(model, frozen);
});

test('ranker checks feature order, training seeds and all reference predictions',()=>{
  assert.throws(()=>validateRanker(model, ['funds','round','gap']));
  for (const patch of [
    {format:'v2'}, {features:['round','funds']}, {training:{}}, {training:{seeds:[]}},
    {training:{seeds:[1.5]}}, {checks:[]}, {checks:[null]}, {checks:[{x:[1,2],score:1}]},
    {checks:[model.checks[0], {...model.checks[1],score:0}]},
    {checks:[{x:[1,5,1],score:NaN}]}, {b2:0.25000002}
  ]) assert.throws(()=>validateRanker({...model,...patch},features));
});

test('ranker rejects malformed parameters, bad input and numeric overflow',()=>{
  for (const patch of [
    {mean:[1,2]}, {scale:[1,0,1]}, {scale:[1,-1,1]}, {scale:[1,1,Infinity]},
    {w1:[]}, {w1:[[1,2,3],[4,5]]}, {w1:[[1,2,NaN],[4,5,6]]},
    {b1:[0]}, {b1:[0,null]}, {w2:[1,2,3]}, {w2:[Infinity,1]}, {b2:[1]}
  ]) assert.throws(()=>validateRanker({...model,...patch},features));
  for (const x of [null, [], [1,2], [1,2,3,4], [1,'2',3], [1,NaN,3], [1,,3], [1,2,Number.MAX_VALUE]]) {
    assert.throws(()=>rankScore(model,x));
  }
});

test('holdout excludes training, unused source openings and threshold-selection seeds',()=>{
  const goal={total:1000,kinds:5,floor:50};
  const training={...model.training,goal,rule:'test',sourceSeeds:[23101,23102,23103]};
  const selected={...model,training,selection:{seeds:[43101,43102],exploratorySeeds:[54101]}};
  checkHoldout(selected,[55101,55102],'test',goal);
  for(const s of [23102,23103,43101,54101]) {
    assert.throws(()=>checkHoldout(selected,[55101,s],'test',goal),/重叠/);
  }
  assert.throws(()=>checkHoldout(selected,[54101],'other',goal),/规则/);
  assert.throws(()=>checkHoldout(selected,[54101],'test',{...goal,kinds:4}),/目标/);
});
