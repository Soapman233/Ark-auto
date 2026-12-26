import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const enabled={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const side=()=>import('../lib/eight-side.mjs');
const card=(id,uid,dir='RIGHT')=>({kind:'chess',uid,id,dir,items:[]});
function row(bonds={精准:210,助力:115,奥术:142}){
  return {round:10,hp:16,shop:5,bonds,units:['★迷迭香','帕拉斯','空弦','霍尔海雅'],
    before:{hp:17,bonds:{精准:190,助力:100,奥术:130}}};
}
function fixture(){
  const defs={preciShip:{name:'精准',countMode:'BOARD',thresholds:[2,3]},
    deputShip:{name:'助力',countMode:'BOARD',thresholds:[2,3]},
    sargonShip:{name:'萨尔贡',countMode:'BOARD',thresholds:[1,2],isCore:true},
    arcaneShip:{name:'奥术',countMode:'BOARD',thresholds:[1,2]}};
  const grants={帕拉斯:['deputShip'],淬羽赫默:['deputShip'],迷迭香:['preciShip','deputShip'],
    空弦:['preciShip'],鸿雪:['preciShip','sargonShip'],替补:['arcaneShip'],罗比菈塔:['deputShip']};
  const gd={bond:id=>defs[id],bondIds:Object.keys(defs),modeInactiveBonds:new Set(),
    chess:id=>({name:id,bonds:grants[id],tier:4}),isGolden:()=>false,baseIdOf:id=>id};
  return {gd,m:{round:11,bondPlayable:id=>id!=='sargonShip',disabledBonds:['sargonShip','deputShip'],
    arkLastRound:row()},lp:15,board:new Map([
      ['1,1',card('帕拉斯',1)],['1,2',card('淬羽赫默',2)],['2,1',card('迷迭香',3)],['3,1',card('鸿雪',4)],
      ['3,2',card('替补',5)]
    ]),hand:[card('罗比菈塔',6)],layers:{deputShip:115,preciShip:210,arcaneShip:80},
    bonds:{deputShip:{active:true,layers:115,tier:2},preciShip:{active:true,layers:210,tier:1},
      arcaneShip:{active:true,layers:80,tier:1}},_legal:()=>true,_roomForOutOfRange:()=>true,
    find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {area:'board',piece,key};
      const i=this.hand.findIndex(p=>p?.uid===uid);
      if(i>=0)return {area:'hand',piece:this.hand[i],idx:i};
    },
    move(uid,{row,col},dir){
      const key=row+','+col,from=this.find(uid);
      if(from.area==='board')this.board.delete(from.key);else this.hand[from.idx]=this.board.get(key);
      from.piece.dir=dir;this.board.set(key,from.piece);return {ok:true};
    }};
}

test('side checkpoint uses completed R10 bonds and honors the active pool',enabled,async()=>{
  const {sideFromRow,sideState,sideFeatures}=await side();
  const ps=fixture(),s=sideState(ps.m,ps);
  assert.deepEqual(s,sideFromRow(row(),['萨尔贡','助力']));
  assert.equal(s.target,'助力');assert.equal(s.primary,'精准');assert.equal(s.rare,true);
  assert.deepEqual(s.x.slice(0,6),[115,16,5,15,210,20]);
  assert.equal(s.x.length,sideFeatures.length);assert.equal(s.x[18],1);
  ps.bonds.deputShip.layers=159;
  assert.deepEqual(sideState(ps.m,ps),s);
  ps.m.bondPlayable=id=>id!=='deputShip';
  assert.equal(sideState(ps.m,ps).target,'奥术');
  ps.m.round=12;assert.equal(sideState(ps.m,ps),null);
});
test('rare bond thresholds reflect different starting stocks, with a fallback to the second bond',enabled,async()=>{
  const {sideFromRow:f}=await side();
  for(const [n,k] of [['萨尔贡',60],['聚合',120],['助力',100]]){
    assert.equal(f(row({精准:230,[n]:k})).target,n);
    assert.equal(f(row({精准:230,[n]:k-1})),null);
  }
  assert.equal(f(row({萨尔贡:110,聚合:150}),['萨尔贡']).target,'聚合');
  assert.equal(f(row({奥术:999,精准:500})).target,'精准');
  assert.equal(f(row({奥术:999,精准:501})),null);
  assert.equal(f(row({调和:700,奥术:149})),null);
  assert.equal(f(row({奥术:220,精准:139})),null);
  assert.equal(f(row({奥术:220,精准:140})).rare,false);
  assert.deepEqual(f(row({精准:180,奥术:180})),f(row({奥术:180,精准:180})));
  assert.equal(f({...row(),hp:6}),null);assert.equal(f(undefined),null);
});
test('protect only one deployed generator per round and stop on low HP or high stacks',enabled,async()=>{
  const {sideState,sidePick}=await side(),ps=fixture(),s=sideState(ps.m,ps);
  const choose=(uid,rec={},r=11)=>sidePick(s,'feed',r,ps,
    [{act:{kind:'sell',uid}},{act:{kind:'bench',uid:2}},{act:{kind:'end'}},{act:{kind:'refresh'}}],
    [6,5,2,3],0,rec);
  const rec={};
  assert.equal(choose(6),0);assert.equal(choose(3,rec),3);assert.equal(choose(3,rec),0);
  assert.equal(choose(1,{},10),0);
  ps.lp=6;assert.equal(choose(1),0);
  ps.lp=15;ps.bonds.deputShip.layers=501;assert.equal(choose(1),0);
  ps.bonds.deputShip.layers=500;ps.board.set('2,2',card('帕拉斯',7));
  assert.equal(choose(1),0);
});
test('pair aims Pallas at a dual member and preserves the current primary grant',enabled,async()=>{
  const {sideState,sideLayout}=await side(),ps=fixture(),s=sideState(ps.m,ps),rec={moves:[]};
  sideLayout(s,'feed','after',11,ps,rec);
  assert.equal(rec.moves.length,0);
  ps._roomForOutOfRange=()=>false;
  ps._legal=(p,a,b)=>a===1&&b===1;
  sideLayout(s,'pair','after',11,ps,rec);
  assert.equal(rec.moves.length,0);
  ps._roomForOutOfRange=()=>true;
  sideLayout(s,'pair','after',11,ps,rec);
  assert.equal(ps.board.get('1,1').dir,'UP');
  assert.equal(ps.board.get('2,1').id,'迷迭香');
  ps.board.set('2,1',card('鸿雪',8));
  sideLayout(s,'pair','after',11,ps,rec);
  assert.equal(ps.board.get('1,1').dir,'UP');
});
test('a reserve can replace only an expendable unit before the bosses',enabled,async()=>{
  const {sideState,sideLayout}=await side(),ps=fixture(),s=sideState(ps.m,ps),rec={moves:[]};
  sideLayout(s,'pair','before',11,ps,rec);
  assert.equal(rec.moves.length,0);
  delete ps.bonds.arcaneShip;
  sideLayout(s,'feed','before',11,ps,rec);
  sideLayout(s,'pair','before',14,ps,rec);
  assert.equal(rec.moves.length,0);
  sideLayout(s,'pair','before',11,ps,rec);
  assert.equal(rec.moves.length,1);
  assert.equal(ps.board.get('3,2').id,'罗比菈塔');
  assert.equal(ps.hand[0].id,'替补');
});
