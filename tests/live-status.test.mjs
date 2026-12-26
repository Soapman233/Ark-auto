import test from 'node:test';
import assert from 'node:assert/strict';
import {appendFileSync,linkSync,mkdtempSync,mkdirSync,writeFileSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createLiveStatus,projectLive} from '../lib/live-status.mjs';

const db={cards:new Set(['异客','铃兰','坚守盾牌']),bonds:new Set(['萨尔贡','奥术'])};
const state={round:13,board:{'11/4':'★异客'},faces:{'11/4':'R'},skills:{'异客':3},skillRound:11,hand:['铃兰']};
const at='2026-12-20T07:01:00.000+00:00';
const shop=(frame,round=13,extra={})=>({frame,at,observation:{round,scene:'shop',hp:20,gold:3,shop:4,
  cards:[{name:'铃兰',cost:3,x:701}],visibleBonds:{'萨尔贡':84,'奥术':45},...extra}});
const policy=(frame,action)=>({frame,at,policy:{q:{action:'duplicate',q:[{id:'duplicate',value:56.14,visits:4}]},
  alpha:{kind:'sell',name:'异客',weight:.93},action,arg:'铃兰',state,execute:true}});
const render=(...rows)=>projectLive(rows.map(x=>JSON.stringify(x)),state,db);

test('one row per round retains distinct last shop, last decision and latest observation',()=>{
  const d=render(shop('1'),policy('1','buy'),shop('2',13,{gold:0}),policy('2','go'),
    {frame:'3',at,observation:{scene:'battle',round:13,hp:19}},shop('4',14));
  assert.equal(d.latest.round,14);
  assert.equal(d.rounds.length,2);
  const [a,b]=d.rounds;
  assert.equal(a.latest.scene,'battle');
  assert.equal(a.latest.hp,19);
  assert.equal(a.shop.gold,0);
  assert.equal(a.bonds.sum,129);
  assert.equal(a.policy.guard.action,'go');
  assert.equal(a.policy.alpha.name,'异客');
  assert.equal(a.policy.q.visits,4);
  assert.equal(b.policy,null);
  assert.equal(d.roster.round,13);
  assert.deepEqual(d.roster.board,[{tile:'11/4',name:'★异客',face:'R',skill:3}]);
  assert.equal(d.roster.skillRound,11);
  assert.equal(d.outcome,null);
});
test('a late round or a bare result scene cannot establish victory or defeat',()=>{
  const result={frame:'z',at,observation:{scene:'result',outcome:'main'}};
  const unknown=render(shop('a',15),result);
  assert.equal(unknown.observedResult,true);
  assert.equal(unknown.outcome,null);
  result.observation.confirmed=true;
  for(const terminal of ['main','hidden','loss']){
    result.observation.outcome=terminal;
    assert.equal(render(shop('a',14),result).outcome,terminal);
  }
  const next=render(shop('a',14),result,shop('b',1));
  assert.equal(next.outcome,null);
  assert.equal(next.rounds.length,1);
  assert.equal(next.rounds[0].round,1);
  assert.equal(render(shop('a',13),shop('b',1)).rounds.length,1);
});
test('only canonical game fields are projected and unrelated frames cannot inject a decision',()=>{
  const privateValue='PRIVATE-PATH-ID';
  const row=shop(privateValue,13,{texts:[{text:privateValue}],cards:[{name:privateValue,cost:2}],
    visibleBonds:{[privateValue]:9,'奥术':2}});
  const p=policy(privateValue,'pause');
  Object.assign(p.policy,{arg:privateValue,privateValue});
  p.policy.alpha.name=privateValue;
  p.policy.alpha.description=privateValue;
  const s={...state,board:{'11/4':privateValue,[privateValue]:'铃兰'},hand:[privateValue],id:privateValue};
  const d=projectLive([row,p,{before:privateValue,gesture:[44,88],reason:privateValue}].map(x=>JSON.stringify(x)),s,db);
  assert.equal(d.rounds[0].bonds.sum,2);
  assert.equal(d.roster.board[0].name,null);
  assert(!JSON.stringify(d).includes(privateValue));
  assert.equal(render(shop('x'),policy('y','buy')).rounds[0].policy,null);
  assert.equal(render(shop('x',14),policy('x','buy')).rounds[0].policy,null);
});
test('read-only store ignores incomplete lines, refreshes on append and tolerates corrupt state',t=>{
  const root=mkdtempSync(join(tmpdir(),'ark-live-status-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  const read=createLiveStatus(root);
  assert.deepEqual(read(),{ready:false});
  const dir=join(root,'.runtime/live-steps');
  mkdirSync(dir,{recursive:true});
  const file=join(dir,'log.jsonl'),saved=join(dir,'state.json');
  const text=JSON.stringify(shop('a'))+'\n'+JSON.stringify(shop('b',14));
  writeFileSync(file,text);
  writeFileSync(saved,'{broken');
  const first=read();
  assert.equal(first.latest.round,13);
  assert(first.partial);
  assert.equal(readFileSync(file,'utf8'),text);
  assert.equal(readFileSync(saved,'utf8'),'{broken');
  appendFileSync(file,'\n');
  writeFileSync(saved,JSON.stringify(state));
  assert.equal(read().latest.round,14);
  assert.equal(read().partial,false);
  assert.equal(read().roster.board[0].name,null);
  linkSync(file,join(root,'duplicate.jsonl'));
  assert.deepEqual(read(),{ready:false,partial:true});
});
