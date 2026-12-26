import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,mkdirSync,writeFileSync,appendFileSync,readFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {extract,transitions,updateShadow,replay,trainLive} from '../tools/rl-replay.mjs';
import {gamma} from '../lib/field-q.mjs';

const first='1000000000001',run='2000000000000';
const shop=(frame,round,hp,gold,level,cost)=>({frame,observation:{
  scene:'shop',round,hp,gold,shop:level,upgrade:{cost},cards:[{name:'杰克',cost:2,x:30}]}});
const act=(before,after,reason)=>[{before,gesture:[100,200],reason},{before,after}];
function fixture(){
  return [shop(first,5,20,11,2,6),...act(first,'b','查看升级'),shop('b',5,20,11,3,6),
    ...act('b','c','升级商店'),shop('c',5,20,5,3,11),...act('c','d','开始回合 5'),
    {frame:'d',observation:{scene:'battle',round:5}},shop('e',6,16,9,3,10)];
}
const encode=rows=>Buffer.from(rows.map(r=>JSON.stringify(r)+'\n').join(''));
const fake=()=>({run,gamma,source:'N15-001',format:'field-q-v2',status:'done',selected:'after',
  stage:'act3autochess_m05',boss:'boss_13',band:'band_mess',modeId:'mode_single_15',
  q:{'r5/ok/small':{upgrade:{visits:3,value:10}},'r6/ok/small':{
    auto:{visits:2,value:8},upgrade:{visits:2,value:9},duplicate:{visits:2,value:14}}}});

test('extract preserves linked evidence but never fabricates a terminal from the final frame',()=>{
  const input=encode([...act('orphan','unknown','checked'),...fixture()]);
  const d=extract(Buffer.concat([input,Buffer.from('{"frame":')]));
  assert.equal(d.bytes,input.length);
  assert.equal(d.detached.length,1);
  assert.equal(d.rounds.length,2);
  assert.equal(d.rounds[1].status,'pending');
  assert.equal(d.rounds[1].reward,null);
  const [row]=transitions(d);
  assert.equal(row.macro,'upgrade');
  assert.deepEqual(row.actions.map(x=>[x.before,x.after]),[[first,'b'],['b','c'],['c','d']]);
  assert.deepEqual(row.reward,{advance:1,hpLost:4,partial:.4,layers:null,terminal:null});
  assert.equal(row.state.cards[0].x,undefined);
  assert.throws(()=>extract(Buffer.from('{oops}\n')),/JSON/);
});
test('gaps, missing launch receipt and uncertain HP are excluded from transitions',()=>{
  const gap=fixture(); gap.at(-1).observation.round=7;
  assert.equal(extract(encode(gap)).rounds[0].status,'gap');
  const reset=fixture(); reset.at(-1).observation.round=1;
  const d=extract(encode(reset));
  assert.notEqual(d.rounds[0].episode,d.rounds[1].episode);
  const hp=fixture(); hp[6].observation.hp=19;
  const missing=fixture().filter(x=>x.after!=='d');
  for(const rows of [gap,reset,hp,missing]) assert.equal(transitions(extract(encode(rows))).length,0);
});
test('a later upgrade, ambiguous gesture or wrong debit cannot stand in for a known first decision',()=>{
  const wrong=fixture(); wrong[6].observation.gold=8;
  const unknown=fixture(); unknown[1].reason='verified';
  const later=[shop('prior',5,20,12,2,6),...act('prior',first,'刷新商店'),...fixture()];
  for(const rows of [wrong,unknown,later]){
    const [row]=transitions(extract(encode(rows)));
    assert.equal(row.macro,null);
    assert.equal(updateShadow(fake(),[row],row.episode).updates.length,0);
  }
});
test('shadow uses only evidenced next choices and one partial TD update, without mutating either parent',()=>{
  const baseline=fake(),rows=transitions(extract(encode(fixture())));
  const shadow=updateShadow(baseline,rows,first);
  const [u]=shadow.updates;
  assert.equal(u.future,8);
  assert.equal(u.delta,.5*(.4+gamma*8-10));
  assert.equal(shadow.q[u.key].upgrade.visits,4);
  assert.deepEqual(baseline,fake());
  assert.deepEqual(updateShadow(baseline,rows,first,shadow),shadow);
  const rich=fixture(); rich.at(-1).observation.gold=10;
  assert.equal(updateShadow(fake(),transitions(extract(encode(rich))),first).updates[0].future,9);
  baseline.q[u.key].upgrade.value=0;
  assert.throws(()=>updateShadow(baseline,rows,first,shadow),/不匹配/);
});
test('append only new transitions, ignore interrupted tails and reject edits to consumed history',t=>{
  const root=mkdtempSync(join(tmpdir(),'ark-rl-replay-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  mkdirSync(join(root,'live-steps'));
  mkdirSync(join(root,'experiments/field-rl'),{recursive:true});
  const original=join(root,'experiments/field-rl',run+'.json');
  const log=join(root,'live-steps/log.jsonl'),out=join(root,'experiments/rl-replay/transitions.jsonl');
  const opts={update:true,report:run,episode:first};
  writeFileSync(original,JSON.stringify(fake()));
  const source=encode(fixture());
  writeFileSync(log,source.subarray(0,source.length-3));
  assert.equal(replay(root).complete,0);
  appendFileSync(log,source.subarray(-3));
  assert.equal(replay(root,opts).newUpdates,1);
  const prior=readFileSync(out,'utf8');
  appendFileSync(log,encode([...act('e','f','开始回合 6'),{frame:'f',observation:{scene:'battle',round:6}},
    shop('g',7,16,11,3,9)]));
  const summary=replay(root,opts);
  assert.equal(summary.complete,2);
  assert.equal(summary.newUpdates,0);
  assert.equal(summary.totalUpdates,1);
  const data=readFileSync(out,'utf8');
  assert(data.startsWith(prior));
  writeFileSync(log,source);
  assert.throws(()=>replay(root,opts),/截断/);
  assert.equal(readFileSync(out,'utf8'),data);
  assert.equal(readFileSync(original,'utf8'),JSON.stringify(fake()));
});

function victory(){
  return [shop(first,13,20,1,4,5),
    {frame:first,policy:{state:{round:13},action:'go',arg:null,execute:true,q:{action:'auto'}}},
    ...act(first,'battle13','开始回合 13'),{frame:'battle13',observation:{scene:'battle',round:13}},
    shop('s14',14,20,3,4,4),...act('s14','popup','开始回合 14'),
    {frame:'popup',observation:{scene:'popup'}},...act('popup','fight','确认准备'),
    {frame:'fight',observation:{scene:'unknown'}},{frame:'final',observation:{scene:'result'}},
    {frame:'fight',reprocessed:true,observation:{scene:'battle',round:14,visibleBonds:{萨尔贡:98,灵巧:76,聚合:71,奥术:49}}},
    {frame:'final',reprocessed:true,observation:{scene:'result',round:14,outcome:'main',level:15,confirmed:true}}];
}
test('a confirmed re-read settles once while keeping visible layers separate from final results',()=>{
  const input=victory();
  const d=extract(encode([...input,input.at(-1)]));
  const rows=transitions(d);
  assert.equal(rows.length,2);
  const t=rows.at(-1);
  assert.equal(t.terminal.outcome,'main');
  assert.equal(t.terminal.visibleBattle.sum,294);
  assert.equal(t.terminal.hp,null);
  assert.equal(t.terminal.layers,null);
  assert.equal(t.macro,null);
  assert.equal(t.next,null);
  assert.deepEqual(t.reward,{advance:1,hpLost:null,partial:51,layers:null,terminal:50});
  assert.equal(updateShadow(fake(),rows,first).updates.length,0);
  assert.equal(d.rounds.at(-1).frames.filter(x=>x.frame==='final').length,1);
});
test('terminal evidence requires a confirmed result from the correct level, round and launch',()=>{
  for(const fields of [{confirmed:false},{round:13},{level:20},{outcome:'ambiguous'}]){
    const input=victory();
    Object.assign(input.at(-1).observation,fields);
    const d=extract(encode(input));
    assert.equal(transitions(d).length,1);
    assert.throws(()=>trainLive(d,first),/终局/);
  }
  const unconfirmed=victory().filter(r=>r.before!=='popup');
  assert.equal(transitions(extract(encode(unconfirmed))).length,1);
  const conflict=victory();
  conflict.push({...conflict.at(-1),observation:{scene:'result',round:14,confirmed:true,outcome:'loss'}});
  assert.throws(()=>extract(encode(conflict)),/冲突/);
  const invalid=victory();
  delete invalid.at(-1).reprocessed;
  assert.throws(()=>extract(encode(invalid)),/重复/);
});
test('live returns propagate once per round without copying proposals or assigning unknown actions',()=>{
  const input=victory();
  input.splice(5,0,{frame:'s14',policy:{state:{round:14},action:'buy',arg:'杰克',execute:true,q:{action:'auto'}}});
  const learned=trainLive(extract(encode(input)),first);
  assert.equal(learned.episodes,1);
  assert.deepEqual(learned.updates.map(u=>u.action),['go','go']);
  assert.deepEqual(learned.updates.map(u=>u.linkedPolicy),[false,true]);
  assert.equal(learned.roundReturns[0].return,1+gamma*51);
  assert.equal(learned.updates[0].target,51);
  const gap=victory().filter(row=>row.before!==first);
  assert.equal(trainLive(extract(encode(gap)),first).roundReturns.length,1);
  const loss=victory();
  loss.at(-1).observation.outcome='loss';
  assert.equal(trainLive(extract(encode(loss)),first).updates[0].target,-10);
});
test('training from a completed log is deterministic and does not require a simulated model',t=>{
  const root=mkdtempSync(join(tmpdir(),'ark-rl-live-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  mkdirSync(join(root,'live-steps'));
  writeFileSync(join(root,'live-steps/log.jsonl'),encode(victory()));
  const opts={episode:first,'train-live':true};
  const result=replay(root,opts);
  assert.equal(result.live.updates,2);
  assert.equal(result.live.terminalReward.terminal,50);
  const file=join(root,'experiments/rl-replay','live-'+first+'.json');
  const original=readFileSync(file,'utf8');
  assert.deepEqual(result,replay(root,opts));
  assert.equal(readFileSync(file,'utf8'),original);
  assert.throws(()=>replay(root,{...opts,update:true,report:run}),/仅接受/);
});
