import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const options={skip:!existsSync(new URL('../.runtime/engine/server/match/bot.js',import.meta.url))};
const load=()=>import('../lib/silver-conditional.mjs');
const core=['佩佩','阿米娅','Mon3tr','凛御银灰'];
const card=id=>({kind:'chess',id});
const action=(kind,idx=0)=>({act:{kind,idx}});
function state(held=[],layers=100){
  return {
    gd:{chess:id=>({name:id.replace(/^★/,'')}),isGolden:id=>id.startsWith('★')},
    m:{pool:{entries:new Map(core.map(id=>[id,{left:2}]))}},
    lp:9,funds:11,board:new Map(),hand:[...held.map(card),null],
    shop:{level:4,slots:core.map(card)},
    bonds:{skillfulShip:{active:true,layers},preciShip:{active:true,layers:155},off:{active:false,layers:999}}
  };
}

test('opportunity needs four available roles, shop level four and a current legal action or held role',options,async()=>{
  const {opportunity}=await load();
  const ps=state(),buy=action('buy');
  const decide=r=>opportunity(r,ps,[buy]);
  for(const r of [6,11])assert.equal(decide(r),null);
  for(const r of [7,10])assert.deepEqual(decide(r).visible,['佩佩']);
  ps.shop.level=3;
  assert.equal(decide(8),null);
  ps.shop.level=5;
  assert.equal(decide(8).round,8);
  for(const id of core){
    ps.m.pool.entries.delete(id);
    assert.equal(decide(8),null);
    ps.m.pool.entries.set(id,{left:2});
  }
  assert.equal(opportunity(8,ps,[action('end')]),null);
  ps.shop.slots[0].sold=true;
  assert.equal(decide(8),null);
  ps.board.set('9,5',card('★佩佩'));
  assert.deepEqual(opportunity(8,ps,[]).held,['佩佩']);
});

test('opportunity counts distinct missing reward choices and ignores held copies, items and inactive layers',options,async()=>{
  const {opportunity,features}=await load();
  const ps=state(['Mon3tr','卡达']);
  ps.board.set('9,5',card('★佩佩'));
  ps.offers=[{slots:[card('佩佩'),card('阿米娅'),card('阿米娅'),{kind:'item'},card('凛御银灰')]}];
  const d=opportunity(7,ps,[0,1,2,3].map(i=>action('offer',i)));
  assert.deepEqual(d.held,['佩佩','Mon3tr']);
  assert.deepEqual(d.visible,['阿米娅']);
  assert.equal(d.reward,true);
  assert.equal(d.x.length,features.length);
  assert.deepEqual(d.x,[7,9,4,11,1,1,100,55,1,0,1,0,1,1,0,1]);
  assert.equal(opportunity(7,ps,[action('offer',0)]).reward,false);
});

test('stage stops on low life, missing Pepe, duplicate parts or inactive skillful',options,async()=>{
  const {stage}=await load();
  const ps=state(core,999);
  ps.lp=8;
  for(const round of [7,9,10,12,13,14,15])assert.equal(stage(round,ps),'base');
  assert.equal(stage(9,state([],0)),'collect');
  assert.equal(stage(10,state(core.slice(1),999)),'base');
  assert.equal(stage(10,state(['佩佩','★佩佩'],999)),'base');
  ps.lp=9;
  ps.bonds.skillfulShip.active=false;
  assert.equal(stage(10,ps),'base');
});

test('stage enforces the exact part and skillful thresholds as the rounds advance',options,async()=>{
  const {stage}=await load();
  for(const [r,n,min] of [[10,2,55],[11,3,100],[12,3,100],[13,4,220],[14,4,430],[15,4,800]]){
    const at=(parts,layers)=>stage(r,state(core.slice(0,parts),layers));
    assert.equal(at(n-1,min),'base','parts R'+r);
    assert.equal(at(n,min-1),'base','layers R'+r);
    assert.equal(at(n,min),r>=14?'finish':'build','at threshold R'+r);
  }
});

test('lane score rewards facing incoming traffic and counts only ordinary ground routes',options,async()=>{
  const {laneScore}=await load();
  const lane={n:3,tiles:['10,7','10,6','10,5','10,4']};
  const opposite={n:10,tiles:['10,4','10,5','10,6']};
  // fieldModel accumulates all non-flying ground flow, including the leader.
  function score(routes){
    const ground=new Map();
    for(const t of routes)if(!t.fly)for(const k of t.tiles)ground.set(k,{flow:(ground.get(k)?.flow??0)+t.n});
    return laneScore({ground,routes});
  }
  const base=score([lane]);
  assert.ok(base('10,5','RIGHT')>base('10,5','LEFT'));
  assert.equal(base('12,4','UP'),0);
  const ignored=[{...opposite,fly:true},{...opposite,lead:true}];
  assert.equal(score(ignored)('10,5','LEFT'),0);
  const mixed=score([lane,...ignored]);
  for(const dir of ['RIGHT','LEFT'])assert.equal(mixed('10,5',dir),base('10,5',dir));
});
