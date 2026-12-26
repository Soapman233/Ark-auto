import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const enabled={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const variety=()=>import('../lib/bond-variety.mjs');
const row=(bonds={莱塔尼亚:350,精准:330,奥术:290})=>({
  round:12,hp:15,shop:5,bonds,units:['★空弦','帕拉斯','霍尔海雅','艾雅法拉'],
  before:{hp:17,bonds:{精准:300,奥术:270,莱塔尼亚:295}},
});
const card=(id,uid)=>({kind:'chess',uid,id,dir:'RIGHT',items:[]});
function fixture(){
  const defs={
    preciShip:{name:'精准',countMode:'BOARD',thresholds:[2,3]},
    arcaneShip:{name:'奥术',countMode:'BOARD',thresholds:[2,3]},
    lethaniaShip:{name:'莱塔尼亚',isCore:true,countMode:'BOARD',thresholds:[3,6]}
  };
  const bonds={帕拉斯:[],空弦:['preciShip'],霍尔海雅:['arcaneShip','preciShip'],
    迷迭香:['preciShip'],替补:[],卡达:['arcaneShip']};
  const gd={bond:id=>defs[id],bondIds:Object.keys(defs),modeInactiveBonds:new Set(),
    chess:id=>({name:id,bonds:bonds[id],tier:3}),baseIdOf:id=>id,isGolden:()=>false};
  return {gd,lp:15,layers:{preciShip:330,arcaneShip:295},bonds:{preciShip:{layers:330,active:true,tier:1}},
    m:{round:13,disabledBonds:['lethaniaShip','preciShip'],bondPlayable:id=>id!=='lethaniaShip',arkLastRound:row()},
    board:new Map([['2,2',card('帕拉斯',1)],['3,2',card('空弦',2)],['1,2',card('霍尔海雅',3)],['2,3',card('替补',4)]]),
    hand:[card('迷迭香',5)],find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {area:'board',piece,key};
      const idx=this.hand.findIndex(p=>p?.uid===uid);
      if(idx!==-1)return {area:'hand',piece:this.hand[idx],idx};
    },
    _legal:()=>true,_roomForOutOfRange:()=>true,
    move(uid,{row,col},dir){
      const key=[row,col].join(','),from=this.find(uid);
      if(from.area==='hand')this.hand[from.idx]=this.board.get(key);
      else this.board.delete(from.key);
      from.piece.dir=dir;
      this.board.set(key,from.piece);
      return {ok:true};
    }};
}

test('R12 snapshot excludes grey cores but allows a live secondary bond listed in the draw',enabled,async()=>{
  const {varietyFromRow,varietyState,varietyFeatures}=await variety();
  const ps=fixture(),expected=varietyFromRow(row(),['莱塔尼亚','精准']);
  assert.equal(expected.target,'精准');
  assert.equal(expected.x.length,varietyFeatures.length);
  assert.deepEqual(expected.x.slice(0,4),[330,15,5,30]);
  ps.bonds.preciShip.layers=352;
  assert.deepEqual(varietyState(ps.m,ps),expected);
  ps.m.bondPlayable=id=>id==='arcaneShip';
  assert.equal(varietyState(ps.m,ps).target,'奥术');
  ps.m.round=14;
  assert.equal(varietyState(ps.m,ps),null);
});

test('thresholds focus a second bond after a first high and skip non-stacking or low counts',enabled,async()=>{
  const {varietyFromRow:f}=await variety();
  assert.equal(f(row({精准:501,奥术:500})).target,'奥术');
  assert.equal(f(row({精准:999,灵巧:200})).target,'灵巧');
  assert.equal(f(row({精准:501,灵巧:199,调和:420})),null);
  assert.equal(f(row({精准:235,莱塔尼亚:235})).target,f(row({莱塔尼亚:235,精准:235})).target);
  assert.equal(f({...row(),round:11}),null);
  assert.equal(f({...row(),hp:0}),null);
  assert.equal(f(undefined),null);
});

test('protect only the last deployed generator on an eligible board',enabled,async()=>{
  const {varietyState,varietyPick}=await variety();
  const ps=fixture(),s=varietyState(ps.m,ps),rec={};
  const choose=(uid,r=13,k='guard')=>varietyPick(s,k,r,ps,
    [{act:{kind:'sell',uid}},{act:{kind:'sell',uid:5}},{act:{kind:'end'}},{act:{kind:'refresh'}}],[4,3,1,2],0,rec);
  assert.equal(choose(2),3);
  assert.deepEqual(rec.variety,[['keep','空弦','sell','refresh']]);
  assert.equal(choose(5),0);
  assert.equal(choose(2,12),0);
  assert.equal(choose(2,14,'off'),0);
  ps.board.set('1,3',card('空弦',6));
  assert.equal(choose(2),0);
  ps.lp=4;
  assert.equal(choose(3),0);
  ps.lp=15;ps.bonds.preciShip.layers=501;
  assert.equal(choose(3),0);
});

test('aim at a target without displacing an operator or violating board limits',enabled,async()=>{
  const {varietyState,varietyLayout}=await variety();
  const ps=fixture(),s=varietyState(ps.m,ps),rec={moves:[]};
  ps._legal=()=>false;
  varietyLayout(s,'guard','after',15,ps,rec);
  assert.equal(rec.moves.length,0);
  ps._legal=()=>true;
  varietyLayout(s,'guard','after',15,ps,rec);
  assert.equal(rec.moves.length,1);
  assert.equal(rec.moves[0][0],'帕拉斯');
  assert.equal(ps.board.get('2,3').id,'替补');
  assert.equal(ps.board.get('2,2').dir,'UP');
});

test('push may promote one reserve but cannot sacrifice a second active stack',enabled,async()=>{
  const {varietyState,varietyLayout}=await variety();
  const ps=fixture(),s=varietyState(ps.m,ps),rec={moves:[]};
  ps.board.set('2,3',card('卡达',4));
  ps.bonds.arcaneShip={active:true,tier:1,layers:295};
  varietyLayout(s,'push','before',13,ps,rec);
  assert.equal(rec.moves.length,0);
  ps.board.set('2,3',card('替补',4));
  delete ps.bonds.arcaneShip;
  varietyLayout(s,'guard','before',13,ps,rec);
  assert.equal(rec.moves.length,0);
  varietyLayout(s,'push','before',13,ps,rec);
  assert.equal(rec.moves.length,1);
  assert.equal(ps.board.get('2,3').id,'迷迭香');
  assert.equal(ps.hand[0].id,'替补');
});
