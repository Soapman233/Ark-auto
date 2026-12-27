// No simulator, historical games, model files or test partitions are opened.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {jobs,validateJob,cardOnly,gate,instrumentTrainer,instrumentAdapter} from '../tools/train-standard-cards.mjs';
import {suggest,schema} from '../tools/desktop_alliance.mjs';

test('exact standard training allocation, no custom jobs',()=>{
  assert.deepEqual(jobs.map(j=>j.style),
    'xiexu sargon leithanien vision siracusa kjerag ursus precision iberia yan'.split(' '));
  for(const [i,j] of jobs.entries()){
    assert.equal(j.start,926100000+i*500);
    assert.equal(j.split,'standard_train062');
    validateJob(structuredClone(j),i);
    assert.throws(()=>validateJob({...j,start:j.start+1},i));
    assert.throws(()=>validateJob({...j,split:'other'},i));
    assert.throws(()=>validateJob(j,i+1));
  }
  assert.ok(Object.isFrozen(jobs)&&jobs.every(Object.isFrozen));
});

test('ordinary and boss preparation floors include the action allowance',()=>{
  for(const [kind,boss,min] of [['buy',false,24.1],['buy',true,38.1],
      ['offer',false,39],['offer',true,53]]){
    for(const guided of [true,false]){
      assert.deepEqual(gate(kind,min-0.001,boss,guided),{
        required:min,eligible:false,adopted:false,reasons:['insufficient_time']});
      assert.deepEqual(gate(kind,min,boss,guided),{
        required:min,eligible:true,adopted:guided,reasons:guided?[]:['control']});
    }
  }
  assert.throws(()=>gate('field',40,false,true));
  assert.throws(()=>gate('buy',NaN,false,true));
});

test('retain the actual best and restore the unfiltered action index',()=>{
  const cands=['field','refresh','field','buy','buy'].map((kind,idx)=>({act:{kind,idx}}));
  const q=cardOnly(cands,new Float32Array([17,20,1,6,5]),1,(subset,scores,best)=>{
    assert.deepEqual(scores,[20,6,5]);
    assert.equal(best,0);
    assert.equal(subset[best],cands[1]);
    return {kind:'buy',action:subset[2].act,index:2};
  });
  assert.equal(q.index,4);
  assert.equal(q.action,cands[4].act);
  assert.equal(cardOnly(cands,[17,20,1,6,5],1,()=>({kind:'protect'})),null);
  assert.equal(cardOnly(cands.slice(0,3),[1,2,3],1,()=>assert.fail('no card')),null);
  assert.throws(()=>cardOnly(cands,[1,2,3,4,5],1,()=>({kind:'buy',action:cands[3].act,index:2})));
});

test('use native card ranking with actual legal alternatives and a cash reserve',()=>{
  const s={id:'vision',main:'main',core:['Core']};
  const item={kind:'chess',id:'core',sold:false};
  const ps={bandId:'band_bonus',shop:{slots:[item],level:3},lp:18,funds:5,hand:[null],
    board:new Map([[0,{kind:'chess',id:'other'}]]),deployCount:1,deployCap:2,
    gd:{chess:id=>({name:id==='core'?'Core':'Other',bonds:[]}),baseIdOf:id=>id},
    priceOf:()=>3,bonds:{}};
  const cands=[{act:{kind:'refresh'}},{act:{kind:'field',uid:3}},{act:{kind:'buy',idx:0}}];
  const propose=()=>cardOnly(cands,[3,2,1],0,(list,scores,best)=>
    suggest(s,{round:4,bondPlayable:()=>true},ps,list,scores,best,new Set()));
  assert.equal(propose().index,2);
  assert.equal(propose().x.length,schema.length);
  ps.funds=4;
  assert.equal(propose(),null);
  ps.funds=5;item.sold=true;
  assert.equal(propose(),null);
});

test('missing or duplicate engine anchors fail before any simulation',()=>{
  const src=readFileSync(new URL('../tools/train-alliance.mjs',import.meta.url),'utf8');
  const patched=instrumentTrainer(src);
  assert.match(patched,/sample\.choose/);
  assert.match(patched,/hidden:null/);
  assert.doesNotMatch(patched,/new Worker\(|await main\(|return async function pair/);
  assert.throws(()=>instrumentTrainer(src.replace('const a=cands[i].act;','')));
  const call='const ok = C.apply(m, ps, c);';
  assert.equal(instrumentAdapter(call).split(call).length,2);
  assert.throws(()=>instrumentAdapter(''));
  assert.throws(()=>instrumentAdapter(call+call));
});
