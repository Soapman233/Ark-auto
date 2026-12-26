import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/sim/dir.js',import.meta.url))};
const load=()=>import('../lib/nine-core.mjs');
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

const state={target:'萨尔贡',round:6};
function two(){
  const ps=fixture();
  ps.board.set('1,4',card('替补'));
  ps.hand=[card('鸿雪'),card('森蚺'),null];
  ps.bonds.lith.layers=ps.layers.lith=501;
  return ps;
}
test('multi-piece swaps finish a core without losing an established high',opts,async()=>{
  const {coreLayout}=await load(),ps=two(),rec={moves:[]};
  coreLayout(state,'core','before',15,ps,rec);
  assert.equal(rec.moves.length,2);
  const list=[...ps.board.values()].map(p=>p.id);
  assert.ok(['异客','鸿雪','森蚺'].every(n=>list.includes(n)));
  assert.equal(list.filter(n=>['鸿雪','普通甲','普通乙'].includes(n)).length,2);
});

test('no partial swap when there is no legal way to preserve an established bond',opts,async()=>{
  const {coreLayout}=await load(),ps=two(),rec={moves:[]};
  ps.hand[0]=card('泡泡');
  coreLayout(state,'core','before',10,ps,rec);
  assert.equal(rec.moves.length,0);
  ps.hand[0]=card('鸿雪');ps._legal=p=>p.id!=='森蚺';
  coreLayout(state,'core','before',10,ps,rec);
  assert.equal(rec.moves.length,0);
});

test('keep the last member through R15 while leaving duplicates and the other plans alone',opts,async()=>{
  const {corePick}=await load(),ps=fixture(),rec={};
  const choices=[act('sell',{uid:'异客'}),act('refresh'),act('end')];
  const choose=p=>corePick(state,p,15,ps,choices,[7,6,3],0,rec);
  assert.equal(choose('early'),0);assert.equal(choose('core'),2);
  ps.board.set('1,2',card('异客',2));assert.equal(choose('core'),0);
});

test('buy the missing core member without overriding upgrades or exhausting funds',opts,async()=>{
  const {corePick}=await load(),ps=fixture(),c=[act('refresh'),act('buy',{idx:1}),act('level')];
  const choose=best=>corePick(state,'core',6,ps,c,[8,3,2],best,{});
  assert.equal(choose(0),1);assert.equal(choose(2),2);
  ps.funds=8;assert.equal(choose(0),0);
  ps.funds=12;ps.lp=6;assert.equal(choose(0),0);
});
