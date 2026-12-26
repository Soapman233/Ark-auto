import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {guardRule,readBranches,shouldChange} from '../lib/bond-evaluation.mjs';

test('a frozen cutoff never intervenes without a decision or at equality',()=>{
  assert.equal(shouldChange({score:null},-1),false);
  assert.equal(shouldChange({score:0.1},0.1),false);
  assert.equal(shouldChange({score:0.11},0.1),true);
});

test('batch replay checks baseline identity, seeds, both continuations and ignored openings',t=>{
  const dir=mkdtempSync(join(tmpdir(),'ark-guard-check-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const save=(name,value)=>writeFileSync(join(dir,name+'.json'),JSON.stringify(value));
  const parent={selection:{threshold:0.1}},rule=guardRule(parent);
  const goal={total:1000,kinds:5,floor:50},features=['hp'];
  const cfg={parent,rule,goal,features,model:null,seeds:[101,102]};
  const model={format:'bond-ranker-v1',features,mean:[0],scale:[1],
    w1:[[1]],b1:[0],w2:[1],b2:0,checks:[{x:[0],score:0}],
    training:{goal,rule,seeds:[1],sourceSeeds:[1,2]},selection:{threshold:0.1,seeds:[3]}};
  const row={seed:101,rounds:[{hp:1},{hp:1}],win:true,total:1000,hiddenCleared:true};
  const pair={seed:101,decision:{round:2,x:[1]},changed:true,reused:false,baseline:row,alternative:{...row,total:1100}};
  const other={...row,seed:102};
  const unchanged={seed:102,decision:null,changed:false,reused:true,baseline:other,alternative:other};
  save('config',cfg);
  save(101,pair);
  save(102,unchanged);
  const load=()=>readBranches(dir,model).pairs;
  assert.deepEqual(load().map(p=>p.score),[Math.tanh(1),null]);
  save(101,{...pair,changed:false});
  assert.throws(load,/缺少替代动作/);
  save(101,{...pair,alternative:{...row,rounds:[{hp:2},{hp:1}]}});
  assert.throws(load);
  save(101,pair);
  save(102,{...unchanged,alternative:{...other,total:500}});
  assert.throws(load);
  save(102,unchanged);
  for(const patch of [{seeds:[101,2]},{seeds:[3]},{seeds:[101,101]},{parent:{}},{model}]){
    save('config',{...cfg,...patch});
    assert.throws(load);
  }
});
