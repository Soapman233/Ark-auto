import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const load=()=>import('../lib/special-court.mjs');
const core=['佩佩','凛御银灰','阿米娅','Mon3tr'];
const piece=(id,uid=id)=>({kind:'chess',id,uid,items:[],dir:'RIGHT'});
const act=(kind,fields={})=>({act:{kind,...fields}});
function fixture(n=4,mode='build'){
  const keys=['2,2','2,1','1,2','1,1'];
  const m={pool:{entries:new Map(core.map(s=>[s,1]))},bondPlayable:id=>id==='skillfulShip'};
  const board=new Map(core.slice(0,n).map((s,i)=>[keys[i],piece(s)]));
  const name=id=>id.replace(/^★/,'');
  const ps={
    m,board,lp:15,funds:12,shop:{level:5,slots:[],upgradePrice:7},offers:[],hand:[null,null],
    gd:{isGolden:id=>id.startsWith('★'),baseIdOf:name,modeInactiveBonds:new Set(),
      bondIds:['skillfulShip','other'],bond:id=>({thresholds:[id==='skillfulShip'?2:1]}),
      chess:id=>({name:name(id),tier:core.includes(name(id))?5:2,
        bonds:core.slice(0,2).includes(name(id))?['skillfulShip']:id==='外援'?['other']:[]})},
    bonds:{skillfulShip:{active:true,layers:200,tier:1}},layers:{skillfulShip:200},
    priceOf:()=>4,completesChessMerge:()=>false,
    find(uid){
      for(const [key,p] of board)if(p.uid===uid)return {key,piece:p,area:'board'};
      return {area:'hand',piece:this.hand.find(p=>p?.uid===uid)};
    },
    deployMap:()=>board,
    _legal:(_p,r,c)=>keys.includes([r,c].join(',')),
    _roomForOutOfRange:()=>true,
    move(uid,{row,col},dir){
      const from=this.find(uid),key=[row,col].join(',');
      assert.ok(this._legal(from.piece,row,col));
      if(from.area==='hand')this.hand[this.hand.indexOf(from.piece)]=board.get(key);
      else {assert.equal(from.key,key);board.delete(key);}
      from.piece.dir=dir;
      board.set(key,from.piece);
      return {ok:true};
    },
  };
  return {ps,m,state:{mode},rec:{moves:[]}};
}
async function pick({ps,m,state,rec},r,cands){
  const {courtPick}=await load();
  return courtPick(r,m,ps,cands,cands.map((_,i)=>-i),0,rec,state);
}

test('build takes a visible missing core only if all four can enter the pool',opts,async()=>{
  const f=fixture(0),cands=[act('skipOffer'),act('offer',{idx:0})];
  f.ps.offers=[{slots:[piece('Mon3tr')]}];
  f.ps.shop.level=4;
  f.m.pool.entries.delete('凛御银灰');
  assert.equal(await pick(f,7,cands),0);
  f.m.pool.entries.set('凛御银灰',1);
  f.state.mode='sustain';
  assert.equal(await pick(f,7,cands),0);
  f.state.mode='build';
  const before=JSON.stringify(f.ps.offers);
  assert.equal(await pick(f,7,cands),1);
  assert.equal(before,JSON.stringify(f.ps.offers));
  assert.deepEqual(f.rec,{moves:[]});
});

test('reserve one refresh and a tier five buy, and pay for only one extra roll per round',opts,async()=>{
  const f=fixture(2),up=[act('end'),act('level')];
  f.ps.shop.level=4;
  f.ps.funds=11;
  assert.equal(await pick(f,8,up),0);
  f.ps.funds=12;
  assert.equal(await pick(f,8,up),1);
  const g=fixture(3),roll=[act('end'),act('refresh')];
  g.ps.funds=4;
  assert.equal(await pick(g,10,roll),0);
  g.ps.funds=5;
  assert.equal(await pick(g,10,roll),1);
  assert.equal(await pick(g,10,roll),0);
  assert.equal(await pick(g,11,roll),1);
});

test('court changes protect life, rival high stacks and completed merges',opts,async()=>{
  const cands=[act('buy',{idx:0}),act('buy',{idx:1})];
  const f=fixture(3);
  f.ps.shop.slots=[piece('外援'),piece('Mon3tr')];
  f.ps.lp=9;
  assert.equal(await pick(f,11,cands),0);
  f.ps.lp=15;
  f.ps.bonds.other={active:true,layers:480};
  assert.equal(await pick(f,11,cands),0);
  f.ps.bonds.other.layers=220;
  f.ps.completesChessMerge=id=>id==='外援';
  assert.equal(await pick(f,11,cands),0);
  f.ps.completesChessMerge=()=>false;
  assert.equal(await pick(f,11,cands),1);
});

test('sustain keeps a unique rear, permits spare copies and releases unsupported boss plans',opts,async()=>{
  const f=fixture(4,'sustain'),sale=[act('sell',{uid:'凛御银灰'}),act('end')];
  assert.equal(await pick(f,12,sale),1);
  f.ps.hand[0]=piece('凛御银灰','替补');
  assert.equal(await pick(f,13,sale),0);
  f.ps.hand[0]=null;
  assert.equal(await pick(f,14,sale),0);
  f.ps.bonds.skillfulShip.layers=880;
  assert.equal(await pick(f,15,sale),1);
  f.ps.bonds.skillfulShip.layers=999;
  assert.equal(await pick(f,15,sale),0);
});

test('one legal bench swap restores the quartet only when other mature bonds survive',opts,async()=>{
  const {courtLayout}=await load();
  const {ps,m,rec,state}=fixture(3);
  ps.board.set('1,1',piece('外援'));
  ps.hand[0]=piece('Mon3tr');
  ps.bonds.other={active:true,layers:320,tier:1};
  courtLayout('before',11,m,ps,rec,state);
  assert.equal(rec.moves.length,0);
  ps.bonds.other.layers=40;
  courtLayout('before',11,m,ps,rec,state);
  assert.equal(ps.board.get('1,1').id,'Mon3tr');
  assert.equal(ps.hand[0].id,'外援');
  courtLayout('after',11,m,ps,rec,state);
  assert.equal(rec.court.behind,'凛御银灰');
  assert.ok(rec.court.full);
  assert.equal(state.courtAt,11);
  assert.equal(ps.board.get('1,2').dir,'UP');
  const before=rec.moves.length;
  courtLayout('after',12,m,ps,rec,state);
  assert.equal(rec.moves.length,before);
});
