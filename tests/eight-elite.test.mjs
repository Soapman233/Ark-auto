import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {test} from 'node:test';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/sim/dir.js',import.meta.url))};
const load=()=>import('../lib/eight-elite.mjs');
const chess=(id,uid=id)=>({id,uid,kind:'chess',items:[]});
const gear=id=>({id,uid:id,kind:'item'});
const act=(kind,props={})=>({act:{kind,...props}});
const buy=idx=>act('buy',{idx}),offer=idx=>act('offer',{idx});
const equip=(name,target='A')=>act('equip',{item:name,target});
function sample(pair=false){
  const board=new Map([['10,6',chess('佩佩','A')],['10,7',chess('卡达')]]);
  const hand=[pair?chess('佩佩','B'):null,null,null];
  const storage=[gear('拟态物质'),gear('博士投影'),gear('寻呼模块')];
  return {
    lp:16,funds:10,hand,board,bonds:{skillfulShip:{active:true,layers:131},arc:{active:false,layers:500}},
    shop:{level:5,upgradePrice:0,freeRefreshes:0,refreshPrice:1,slots:[chess('佩佩'),chess('Mon3tr')]},
    gd:{isGolden:id=>id.startsWith('★'),chess:id=>({name:id.replace(/^★/,''),price:4}),item:id=>({name:id})},
    itemCards:()=>storage,priceOf:()=>4,completesChessMerge:id=>id==='佩佩'&&pair
  };
}

test('the elite checkpoint has only the current board and previous completed round',opts,async()=>{
  const {eliteFeatures,eliteState}=await load(),ps=sample(true);
  const history={8:{court:{full:true}},9:{court:{full:false}}};
  const s=eliteState(9,ps,history);
  assert.equal(s.target,'灵巧');
  assert.deepEqual(s.x,[9,16,5,10,2,2,1,131,0,1,1,1,1,1]);
  assert.equal(s.x.length,eliteFeatures.length);
  assert.equal(eliteState(8,ps,history).x.at(-1),0);
  ps.board.delete('10,6');
  assert.equal(eliteState(10,ps,history).x[6],0);
  ps.hand[0]=null;
  assert.equal(eliteState(10,ps,history),null);
});

test('disabled, depleted, outside-window and elite positions leave all prior records intact',opts,async()=>{
  const {eliteState,elitePick}=await load();
  for(const round of [7,8,10,12,13]){
    const ps=sample(),rec={mode:'build',picks:[['buy','佩佩']]};
    if(round===8)ps.lp=8;
    if(round===10)ps.board.get('10,6').id='★佩佩';
    if(round===12)ps.board.delete('10,6');
    assert.equal(eliteState(round,ps,{}),null);
    assert.equal(elitePick('invest',round,ps,[act('end'),equip('博士投影')],[5,1],0,0,rec),0);
    assert.deepEqual(rec,{mode:'build',picks:[['buy','佩佩']]});
  }
  const ps=sample(),rec={};
  assert.equal(elitePick(null,9,ps,[],[],2,2,rec),2);
  assert.deepEqual(rec,{});
});

test('only legal offers and purchases can merge, and a selected level remains intact',opts,async()=>{
  const {elitePick}=await load(),ps=sample(true),rec={};
  const pick=(cands,i=0)=>elitePick('merge',8,ps,cands,[5,3,1],0,i,rec);
  assert.equal(pick([act('end'),buy(1)]),0);
  assert.equal(pick([act('end'),buy(0),act('level')],2),2);
  ps.shop.slots[0].sold=true;
  assert.equal(pick([act('end'),buy(0)]),0);
  ps.shop.slots[0].sold=false;
  ps.shop.level=4;ps.shop.upgradePrice=7;
  assert.equal(pick([act('end'),buy(0)]),0);
  assert.deepEqual(rec,{});
  ps.funds=11;
  assert.equal(pick([act('end'),buy(0)]),1);
  ps.offers=[{slots:[chess('卡达'),chess('佩佩')]}];ps.funds=0;
  assert.equal(pick([offer(0),offer(1)]),1);
  assert.equal(rec.elite.length,2);
});

test('invest accepts a second copy only when space and resources permit',opts,async()=>{
  const {elitePick}=await load(),ps=sample();
  const pick=(plan='invest',i=0)=>elitePick(plan,9,ps,[act('end'),buy(0),buy(1)],[5,3,1],0,i,{});
  assert.equal(pick('merge'),0);
  assert.equal(pick('invest',2),2); // Mon3tr still missing
  assert.equal(pick(),1);
  ps.lp=11;assert.equal(pick(),0);ps.lp=12;
  ps.hand=[null,chess('卡达')];assert.equal(pick(),0);
  ps.offers=[{slots:[chess('卡达'),chess('佩佩')]}];
  assert.equal(elitePick('invest',9,ps,[offer(0),offer(1)],[8,7],0,0,{}),1);
});

test('item targeting follows the held operator, delayed projection and double-copy conditions',opts,async()=>{
  const {elitePick}=await load(),ps=sample(),pair=sample(true);
  const pick=(p,c,plan='merge')=>elitePick(plan,11,p,[act('end'),...c],[8,7,6],0,0,{});
  assert.equal(pick(ps,[equip('拟态物质')]),0);
  assert.equal(pick(ps,[equip('博士投影','卡达')]),0);
  assert.equal(pick(ps,[equip('博士投影')]),1);
  assert.equal(pick(pair,[equip('拟态物质')]),1);
  assert.equal(pick(pair,[equip('拟态物质'),buy(0)]),2);
  assert.equal(pick(ps,[equip('寻呼模块')]),0);
  assert.equal(pick(ps,[equip('寻呼模块')],'invest'),1);
  ps.board.get('10,6').items=[gear('博士投影')];
  assert.equal(pick(ps,[equip('博士投影')]),0);
});

test('pair protection and finishing refresh are bounded, without looping through swaps',opts,async()=>{
  const {elitePick}=await load(),ps=sample(true),rec={};
  const cands=[act('sell',{uid:'B'}),act('field'),act('bench'),act('refresh'),act('end')];
  assert.equal(elitePick('merge',10,ps,cands,[9,8,7,5,6],0,0,rec),4);
  const finish=(original=4)=>elitePick('invest',10,ps,cands,[1,2,3,4,5],original,4,rec);
  assert.equal(finish(0),4);
  ps.funds=4;assert.equal(finish(),4);
  ps.funds=5;assert.equal(finish(),3);
  assert.equal(finish(),4);
  for(let i=0;i<10;i++)elitePick('merge',10,ps,cands,[9,8,7,5,6],0,0,rec);
  assert.equal(rec.elite.length,4);
});


test('when protecting the formation, elite pursuit no longer overrides a defensive choice',opts,async()=>{
  const {controller8}=await import('../lib/eight-control.mjs');
  const ps=sample(true),points={};
  const ctrl=await controller8({force:'invest',courtOnly:true},points);
  ctrl.observe(10,{},ps,true,{});
  const record={},pick=()=>ctrl.elitePick(12,ps,[act('end'),equip('拟态物质')],[8,1],0,0,record);
  assert.equal(pick(),1);
  for(const plan of ['guard','exit']){
    points.eight.escape={plan};
    assert.equal(pick(),0);
  }
  assert.equal(record.elite.length,1);
});
