import {test} from 'node:test';
import assert from 'node:assert/strict';
import {context,controller,newPolicy,learn,checkPolicy} from '../lib/alpha-bandit.mjs';

test('learning uses both legal layouts and evaluation excludes unexplored choices',()=>{
  const p=newPolicy(15),train=controller(p,true);
  const open={round:1,hp:18,layers:0};
  assert.equal(train.choose(open),'net');
  assert.equal(train.choose({...open,round:2}),'engine');
  assert.equal(controller(p).choose(open),'net');
  assert.equal(context({...open,round:10,hp:4}),'critical');
  assert.equal(context({...open,round:14,hp:4}),'main');
  assert.equal(context({...open,round:15,hp:4}),'hidden');
  assert.throws(()=>newPolicy(5));
});

test('discounted return incorporates only combat layer gain, damage, terminal success and failure',()=>{
  const fit=(win,hiddenCleared)=>{
    const p=newPolicy(20),train=controller(p,true);
    for (const round of [14,15]) train.choose({round,hp:10,layers:20});
    const result={win,hiddenCleared,total:1020,rounds:[
      {round:14,before:{hp:10,layers:30},layers:30,hp:9},
      {round:15,before:{hp:9,layers:910},layers:1020,hp:9}
    ]};
    learn(p,train.decisions,result);
    assert.equal(p.episodes,1);
    assert.equal(train.decisions[0].gain,0);
    assert.equal(train.decisions[0].lost,1);
    assert.equal(train.decisions[1].gain,110);
    return p;
  };
  const p=fit(true,true);
  assert.equal(checkPolicy(p,20),p);
  assert.throws(()=>checkPolicy(p,15));
  assert.throws(()=>checkPolicy({...p,contexts:{}},20));
  assert.equal(p.contexts.hidden.net.mean,6);
  assert.equal(p.contexts.main.net.mean,5-.6+.78*6);
  assert.ok(fit(true,false).contexts.main.net.mean<p.contexts.main.net.mean);
  const early=newPolicy(20);
  learn(early,[{round:1,key:'open',action:'net'}],{win:false,total:0,
    rounds:[{round:1,before:{hp:18,layers:20},layers:0,hp:0}]});
  assert.ok(early.contexts.open.net.mean < -10);
  assert.throws(()=>learn(p,[],{rounds:[]}));
});

test('frozen decisions depend on learned outcomes and never update the policy',()=>{
  const p=newPolicy(20);
  const state={round:9,hp:18,layers:300};
  p.contexts.stack={net:{n:4,mean:0},engine:{n:5,mean:1}};
  const frozen=JSON.stringify(p);
  const agent=controller(p);
  assert.equal(agent.choose(state),'engine');
  assert.equal(agent.choose({...state,round:10}),'engine');
  assert.equal(JSON.stringify(p),frozen);
});
