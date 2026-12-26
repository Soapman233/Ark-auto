import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {retained,score10} from '../lib/ten-metrics.mjs';
import {features,firstChoice,candidates} from '../lib/ten-choice.mjs';
import {tempoPick} from '../lib/ten-tempo.mjs';
const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
function game(t,hidden=true){
  return {win:true,hidden,effective:0,streak:0,rear:0,skill:0,peak:t,high:t>500?['萨尔贡']:[],bonds:{萨尔贡:t}};
}
test('only active bonds in double clears count towards the target',()=>{
  const rows=[199,200,399,400,500,501,999].map(t=>({chosen:game(t)}));
  rows.push({chosen:game(501,false)});
  const s=score10(rows,'chosen');
  assert.equal(s.rareMid,6);
  assert.equal(s.rareNear,4);
  assert.equal(s.rareHigh,2);
  assert.equal(s.capped,1);
});
test('changing the leading bond cannot mask a lost high, cap or court',()=>{
  assert.ok(!retained({base:game(501),chosen:{...game(450),high:['精准'],peak:700}}));
  assert.ok(!retained({base:game(999),chosen:game(998)}));
  assert.ok(!retained({base:game(200),chosen:game(800,false)}));
  assert.ok(!retained({base:{...game(999),effective:1,skill:999},chosen:game(999)}));
  assert.ok(retained({base:game(500),chosen:game(501)}));
});
test('select at most the first chronological opportunity above its own threshold',()=>{
  const x=features.map(()=>0),state={x},model={protect:true,policy:{item:{limit:.4},field:{limit:.5}},
    nets:{item:{features,mean:x,scale:x.map(()=>1),w1:[],b2:.4},field:{features,mean:x,scale:x.map(()=>1),w1:[],b2:.8}}};
  const events={item:{state},field:{state},protect:{state:{}}};
  assert.equal(firstChoice(model,events),'field');
  model.nets.item.b2=.45;
  assert.equal(firstChoice(model,events),'item');
  model.policy.item=model.policy.field=null;
  assert.equal(firstChoice(model,events),'protect');
});
test('availability and the stack cap take precedence over owned cards',()=>{
  const gd={chess:id=>({name:id})},ps={board:new Map(),gd,
    hand:['迷迭香','纯烬艾雅法拉','鸿雪'].map(id=>({kind:'chess',id})),
    bonds:{docShip:{active:true,layers:501},deputShip:{active:true,layers:500},sargonShip:{active:true,layers:200}}};
  assert.deepEqual(candidates({bondPlayable:k=>k!=='sargonShip'},ps,true),['助力']);
});
test('later timing is separate from early actions and keeps a three-coin reserve',()=>{
  const ps={board:new Map(),shop:{level:4,upgradePrice:4,slots:[]},funds:8,hand:[null]};
  const args=[10,ps,[{act:{kind:'refresh'}},{act:{kind:'level'}}],[3,2],0,{}];
  assert.equal(tempoPick({target:'助力'},'level',...args),0);
  ps.funds=7;
  assert.equal(tempoPick({target:'助力'},'rush',...args),0);
  ps.funds=8;
  assert.equal(tempoPick({target:'助力'},'rush',...args),1);
});
test('guard simulates immediate deactivation without mutating live state',opts,async()=>{
  const {protectPick}=await import('../lib/ten-protect.mjs');
  const gd={chess:id=>({name:id,bonds:['sargonShip']}),isGolden:()=>false,baseIdOf:id=>id,bondIds:['sargonShip'],
    bond:()=>({thresholds:[2],name:'萨尔贡'}),modeInactiveBonds:new Set()};
  const piece=(id,uid)=>({kind:'chess',id,uid}),key='1,1',card=piece('佩佩',0);
  const ps={lp:10,gd,board:new Map([[key,card],['1,2',piece('鸿雪',1)]]),hand:[null],layers:{},m:{},
    find:()=>({piece:card,key}),bonds:{sargonShip:{active:true,layers:500}}};
  const acts=[{act:{kind:'bench',uid:0}},{act:{kind:'end'}},{act:{kind:'sell',uid:0}}];
  const pick=(r,alt=false)=>protectPick(r,ps,acts,[10,1,9],0,alt);
  assert.equal(pick(15),undefined);
  assert.equal(pick(12,true),undefined);
  assert.equal(pick(13,true).alternative,1);
  ps.lp=9;
  assert.equal(pick(13,true),undefined);
  ps.bonds.sargonShip.layers=501;
  assert.equal(pick(14),undefined);
  assert.equal(pick(15).state.card,'佩佩');
  assert.equal(ps.board.get(key),card);
  assert.equal(ps.hand[0],null);
  ps.board.set('2,2',piece('异客',2));
  assert.equal(pick(15),undefined);
});