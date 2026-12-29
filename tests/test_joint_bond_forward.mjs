import {test} from 'node:test';
import assert from 'node:assert/strict';
import {decideRetention} from '../tools/joint_bond_forward.mjs';

function fixture(){
  const model={features:['round','funds','vacancies','spareSeconds','life','sellingNewMember','kjerag'],
    targets:['win','hidden','alive','formed'],arms:['original','end','alternative'],
    coefficient:Array.from({length:7},()=>Array(8).fill(0)),intercept:Array(8).fill(0),
    deployable:false,canClick:false,deviceInputs:0,offline:true};
  const board={style:'xiexu',cap:8,deploy:6,funds:6,lp:12,active:['kjeragShip']};
  const guard={origin:8,target:8,bond:'kjeragShip',round:5};
  return [model,board,guard,52.5,15];
}

test('no expected main gain or reduced survival keeps the original choice',()=>{
  const a=fixture();
  a[0].intercept=[0,1,1,1,1,1,-.01,1];
  assert.equal(decideRetention(...a),0);
  a[0].intercept[6]=0;
  assert.equal(decideRetention(...a),2);
});
test('only use the seven observed features, with the Python normalization',()=>{
  const a=fixture();
  a[0].coefficient.forEach(row=>row[0]=1);
  a[0].intercept[4]=4.5;
  assert.equal(decideRetention(...a),1);
  a[2].origin=1;
  assert.equal(decideRetention(...a),2);
  a[1].funds=999;
  a[0].intercept[4]=4.1;
  assert.equal(decideRetention(...a),2);
});
test('reject non-finite, executable, stale or misordered inputs',()=>{
  for(const edit of [a=>a[0].coefficient[3][0]=NaN,a=>a[0].arms.reverse(),a=>a[0].canClick=true,
                      a=>a[0].deviceInputs=1,a=>a[1].active=[],a=>a[1].lp=Infinity,
                      a=>a[2].round=11,a=>a[3]=a[4]]){
    const a=fixture();edit(a);
    assert.throws(()=>decideRetention(...a));
  }
});
