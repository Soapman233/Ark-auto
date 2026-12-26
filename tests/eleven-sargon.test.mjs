import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const options={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const mod=options.skip?{}:await import('../lib/eleven-sargon.mjs');
const pick=(ps,r=14,cells=['sell','bench','refresh','end'],uid=1)=>
  mod.sargon(r,ps.m,ps,cells.map(kind=>({act:{kind,uid,idx:0}})),[19,14,1,8],0);
const align=(ps,r=14,when='after')=>{
  const rec={moves:[]};
  mod.sargonLayout(when,r,ps.m,ps,rec);
  return rec.moves;
};
function fixture(extra={}){
  const specs={sargonShip:{name:'萨尔贡',thresholds:[3,6],isCore:true},
    skillfulShip:{name:'灵巧',thresholds:[2]},preciShip:{name:'精准',thresholds:[2]}};
  const types={佩佩:['sargonShip','skillfulShip'],鸿雪:['sargonShip','preciShip'],异客:['sargonShip'],
    森蚺:['sargonShip'],帕拉斯:['skillfulShip'],隐德来希:['skillfulShip'],迷迭香:['preciShip']};
  const base=id=>id.replace(/^★/,'');
  const gd={bondIds:Object.keys(specs),bond:id=>specs[id],modeInactiveBonds:new Set(),baseIdOf:base,
    isGolden:id=>id.startsWith('★'),chess:id=>({name:base(id),bonds:types[base(id)]??[]})};
  let uid=0;
  const card=id=>({uid:++uid,id,kind:'chess',items:[],dir:'RIGHT'});
  const cells={'1,1':'★佩佩','2,1':'鸿雪','3,1':'★异客',...extra};
  return {gd,m:{bondPlayable:k=>k==='sargonShip',arkLastRound:{
    bonds:{萨尔贡:249,灵巧:245},before:{bonds:{萨尔贡:199,灵巧:219}}}},
    board:new Map(Object.entries(cells).map(([key,id])=>[key,card(id)])),
    hand:[null,card('帕拉斯')],shop:{slots:[card('鸿雪')]},funds:6,lp:16,
    bonds:{sargonShip:{count:3,active:true,layers:249},skillfulShip:{count:2,active:true,layers:245}},
    priceOf:()=>4,completesChessMerge:()=>true,
    find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {area:'board',piece,key};
      const idx=this.hand.findIndex(q=>q?.uid===uid);
      if(idx>=0)return {area:'hand',piece:this.hand[idx],idx};
    },
    _legal:()=>true,_roomForOutOfRange:()=>true,
    move(uid,{row,col},dir){
      const from=this.find(uid);
      assert.equal(from.key,row+','+col);
      from.piece.dir=dir;
      return {ok:true};
    }};
}

test('disabling a live Sargon gets a legal non-removal without mutating the board or hand',options,()=>{
  const ps=fixture(),copy=structuredClone([ps.board,ps.hand]);
  const choice=pick(ps);
  assert.equal(choice.i,3);
  assert.equal(choice.target,'萨尔贡');
  assert.deepEqual(choice.detail,{card:'佩佩',from:'sell',to:'end',deactivate:true,layers:249});
  assert.equal(choice.x.length,mod.sargonFeatures.length);
  assert.ok(choice.x.every(Number.isFinite));
  assert.equal(choice.x[4],349);
  assert.equal(choice.x[7],26);
  assert.deepEqual(pick(ps),choice);
  assert.equal(pick(ps,14,['bench','sell','refresh','end'],3).detail.card,'异客');
  assert.deepEqual([ps.board,ps.hand],copy);
});

test('the R14 skill lead is protected before a Pepe handoff, while an established Sargon survives R15',options,()=>{
  const ps=fixture();
  ps.bonds.skillfulShip.layers=339;
  assert.equal(pick(ps),null);
  ps.bonds.sargonShip.layers=547;
  assert.equal(pick(ps,15).detail.layers,547);
  assert.deepEqual(align(ps,15),[]);
});

test('a unique recurrent stacker may stay, but a duplicate and a redundant merchant can leave',options,()=>{
  const ps=fixture({'4,1':'森蚺'});
  assert.equal(pick(ps).detail.deactivate,false);
  assert.equal(pick(ps,14,['sell','end'],3),null);
  ps.board.set('4,2',{uid:20,kind:'chess',id:'佩佩'});
  assert.equal(pick(ps),null);
});

test('no reroute outside the health, pool, shop and board constraints',options,()=>{
  const ps=fixture();
  assert.equal(pick(ps,10),null);
  assert.equal(pick(ps,14,['sell','bench']),null);
  assert.equal(pick(ps,14,['sell','end'],ps.hand[1].uid),null);
  ps.lp=9;
  assert.equal(pick(ps),null);
  ps.lp=14;
  ps.offers=[{}];
  assert.equal(pick(ps),null);
  ps.offers=[];
  ps.m.bondPlayable=()=>false;
  assert.equal(pick(ps),null);
});

test('an affordable, immediately merging source may replace a reroll',options,()=>{
  const ps=fixture(),buy=()=>pick(ps,12,['refresh','buy','end']);
  assert.equal(buy().i,1);
  assert.equal(buy().x[16],1);
  ps.completesChessMerge=()=>false;
  assert.equal(buy(),null);
  ps.completesChessMerge=()=>true;
  ps.funds=3;
  assert.equal(buy(),null);
  ps.funds=5;
  assert.equal(pick(ps,15,['refresh','buy','end']),null);
});

test('rotating Pepe targets her rear neighbor without breaking SilverAsh or other strong lines',options,()=>{
  const ps=fixture();
  assert.deepEqual(align(ps,14,'before'),[]);
  assert.equal(align(ps).length,1);
  assert.equal(ps.board.get('1,1').dir,'DOWN');
  assert.deepEqual(align(fixture({'1,0':'凛御银灰'})),[]);
  assert.deepEqual(align(fixture({'1,0':'隐德来希'})),[]);
  const court=fixture({'4,1':'凛御银灰','4,2':'阿米娅','4,3':'Mon3tr'});
  assert.equal(pick(court),null);
  assert.deepEqual(align(court),[]);
});
