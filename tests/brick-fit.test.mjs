import test from 'node:test';
import assert from 'node:assert/strict';
import {fit} from '../lib/brick-fit.mjs';
import {checkHoldout,rankScore} from '../lib/bond-ranker.mjs';
import {stackGoal} from '../web/bond-levels.js';

function dataset(mode){
  const rows=Array.from({length:32},(_,i)=>({
    seed:32-i,x:[i%2,i%4,1],delta:i%2?5:-5
  }));
  return {rule:'brick-v1-'+mode,goal:stackGoal,features:['visible','round','constant'],
    seeds:[33,...rows.map(row=>row.seed)],rows};
}

test('brick fit rejects mislabeled, duplicate and non-finite samples before Python starts',()=>{
  const d=dataset('bridge');
  const bad=patch=>fit({bridge:{...d,...patch}});
  assert.throws(()=>fit({other:d}),/未知/);
  assert.throws(()=>bad({rule:'brick-v1-relay'}),/手法/);
  assert.throws(()=>bad({goal:{...stackGoal,highAbove:499}}),/目标/);
  assert.throws(()=>bad({features:['x','x','y']}),/特征/);
  assert.throws(()=>bad({seeds:d.seeds.slice(0,1)}),/未登记/);
  assert.throws(()=>bad({rows:[...d.rows,d.rows[0]]}),/重复/);
  assert.throws(()=>bad({rows:[{...d.rows[0],delta:Infinity}]}),/训练行/);
});

test('CUDA fits each brick head and JS reproduces predictions and source exclusions',
  {skip:process.env.ARK_BRICK_CUDA_TEST!=='1'},()=>{
    assert.deepEqual(fit({}),{device:'cuda',nets:{}});
    const modes=['bridge','protect','relay'];
    const data=Object.fromEntries(modes.map(mode=>[mode,dataset(mode)]));
    const {nets,device}=fit(data);
    assert.equal(device,'cuda');
    for(const mode of modes){
      const net=nets[mode];
      assert.equal(net.training.rows,32);
      assert.ok(rankScore(net,[1,1,1])>0);
      assert.ok(rankScore(net,[0,0,1])<0);
      assert.throws(()=>checkHoldout(net,[33],data[mode].rule,stackGoal),/重叠/);
      checkHoldout(net,[34],data[mode].rule,stackGoal);
    }
  });
