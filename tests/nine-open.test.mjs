import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/sim/dir.js',import.meta.url))};
const load=()=>import('../lib/nine-open.mjs');
const card=(id,uid=id)=>({kind:'chess',id,uid,items:[]});
const act=(kind,args={})=>({act:{kind,...args}});
function fixture(){
  const defs={sargonShip:{name:'萨尔贡',isCore:true,thresholds:[3,6]},
    lith:{name:'精准',thresholds:[2]},lethaniaShip:{name:'莱塔尼亚',isCore:true,thresholds:[3,6]}};
  const members={鸿雪:['sargonShip','lith'],异客:['sargonShip'],泡泡:['sargonShip'],森蚺:['sargonShip'],
    莎草:['sargonShip'],普通甲:['lith'],普通乙:['lith']};
  const gd={bond:k=>defs[k],isGolden:id=>id.startsWith('★'),chess:id=>({name:id.replace(/^★/,''),
    tier:2,bonds:members[id.replace(/^★/,'')]??[]}),baseIdOf:id=>id.replace(/^★/,''),
    modeInactiveBonds:new Set(),bondIds:Object.keys(defs)};
  return {m:{round:6,bondPlayable:k=>k==='sargonShip'},gd,lp:18,funds:10,
    board:new Map([['1,1',card('异客')],['1,2',card('普通甲')],['1,3',card('普通乙')],['1,4',card('泡泡')]]),
    hand:[null,null,null],shop:{slots:[card('森蚺'),card('鸿雪')],level:3,upgradePrice:5},
    layers:{lith:58},bonds:{sargonShip:{layers:0,active:false,tier:0},lith:{layers:58,active:true,tier:1}},
    priceOf:()=>4,completesChessMerge:()=>false,_legal:()=>true,
    find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {piece,area:'board',key};
      const idx=this.hand.findIndex(p=>p?.uid===uid);
      if(idx!==-1)return {area:'hand',idx,piece:this.hand[idx]};
    },
    move(uid,{row,col},dir){
      const key=row+','+col,f=this.find(uid);
      this.hand[f.idx]=this.board.get(key);f.piece.dir=dir;this.board.set(key,f.piece);
      return {ok:true};
    }};
}

test('R6 requires current, distinct, playable pieces or a visible shop/reward route',opts,async()=>{
  const {openState,openFeatures}=await load(),ps=fixture();
  const state=()=>openState(ps.m,ps);
  assert.equal(state().target,'萨尔贡');
  assert.equal(state().x.length,openFeatures.length);
  assert.deepEqual(state().x.slice(5,8),[2,2,2]);
  ps.m.round=5;assert.equal(state(),null);ps.m.round=6;
  ps.board.delete('1,4');ps.hand[1]=card('★异客');
  ps.shop.slots=[card('异客'),{...card('鸿雪'),sold:true}];
  assert.equal(state(),null);
  ps.offers=[{slots:[card('鸿雪')]}];
  assert.deepEqual(state().x.slice(5,8),[1,1,1]);
  ps.m.bondPlayable=()=>false;assert.equal(state(),null);
});

test('protect level, reserve, valuable merge and stronger established plans',opts,async()=>{
  const {openState,openPick}=await load(),ps=fixture(),state=openState(ps.m,ps);
  const c=[act('refresh'),act('buy',{idx:1}),act('level'),act('buy',{idx:0})];
  const pick=(best=0,rec={},r=6)=>openPick(state,'early',r,ps,c,[7,3,6,1],best,rec);
  const rec={};
  assert.equal(pick(2),2);assert.equal(pick(0,rec),1);assert.equal(pick(0,rec),0);
  assert.deepEqual(rec.openBuy,['萨尔贡','鸿雪','refresh','buy']);
  assert.equal(pick(0,{},11),0);
  ps.funds=8;assert.equal(pick(),0);ps.funds=10;
  ps.hand=[null,card('普通甲'),card('普通乙')];assert.equal(pick(),0);
  ps.hand=[null,null,null];ps.lp=8;assert.equal(pick(),0);assert.equal(openState(ps.m,ps),null);
  ps.lp=18;ps.bonds.lethaniaShip={active:true,layers:120};
  assert.equal(pick(),0);assert.equal(openState(ps.m,ps),null);
  delete ps.bonds.lethaniaShip;
  ps.hand=[card('阿米娅'),card('佩佩'),card('凛御银灰')];
  assert.equal(openState(ps.m,ps),null);
});

test('only commit protects the final core copy and extends a complete route with a generator',opts,async()=>{
  const {openState,openPick}=await load(),ps=fixture(),s=openState(ps.m,ps);
  const rec={},choices=[act('sell',{uid:'异客'}),act('refresh'),act('end')];
  const pick=p=>openPick(s,p,8,ps,choices,[6,5,3],0,rec);
  assert.equal(pick('early'),0);
  assert.equal(pick('commit'),2);
  assert.equal(pick('commit'),0);
  ps.hand[0]=card('莎草');ps.bonds.sargonShip.active=true;
  const offer=[act('offer',{idx:0}),act('offer',{idx:1})];
  ps.offers=[{slots:[card('普通甲'),card('鸿雪')]}];
  const take=p=>openPick(s,p,8,ps,offer,[7,4],0,{});
  assert.equal(take('early'),0);
  assert.equal(take('commit'),1);
  ps.hand[1]=card('森蚺');
  assert.equal(take('commit'),0);
});

test('only activate a distinct third member when prior bond tiers survive the swap',opts,async()=>{
  const {openState,openLayout}=await load(),ps=fixture(),state=openState(ps.m,ps);
  const rec={moves:[]},tryIt=()=>openLayout(state,'early','before',7,ps,rec);
  ps.hand[0]=card('森蚺');tryIt();assert.equal(rec.moves.length,0);
  ps.hand[0]=card('鸿雪');ps._legal=()=>false;tryIt();assert.equal(rec.moves.length,0);
  ps._legal=()=>true;tryIt();
  assert.equal(rec.moves.length,1);
  assert.equal(ps.board.get('1,2').id,'鸿雪');
  assert.equal(ps.hand[0].id,'普通甲');
});
