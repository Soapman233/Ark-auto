import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const layout=async(ps,target,plan='focus',when='after',r=10)=>{
  const {formationLayout}=await import('../lib/ten-formation.mjs');
  const rec={moves:[]};
  formationLayout({target},plan,when,r,ps,rec);
  return rec.moves;
};
function fixture(cells,reserve=[]){
  const types={帕拉斯:['deputShip'],迷迭香:['deputShip','preciShip'],罗比菈塔:['deputShip'],鸿雪:['sargonShip','preciShip'],
    纯烬艾雅法拉:['docShip'],风絮:['docShip'],佩佩:['sargonShip'],替补:['arcaneShip'],远程:['preciShip']};
  const specs={deputShip:{thresholds:[2,3]},sargonShip:{thresholds:[3],isCore:true},docShip:{thresholds:[2]},
    arcaneShip:{thresholds:[1]},preciShip:{thresholds:[2,3]}};
  const gd={chess:id=>({name:id,tier:3,bonds:types[id]??[]}),isGolden:()=>false,
    baseIdOf:id=>id,bondIds:Object.keys(specs),bond:id=>specs[id],modeInactiveBonds:new Set()};
  let serial=0;
  const card=id=>({id,kind:'chess',uid:++serial,items:[],dir:'RIGHT'});
  return {gd,m:{bondPlayable:()=>true},lp:16,
    board:new Map(Object.entries(cells).map(([k,id])=>[k,card(id)])),hand:reserve.map(card),
    bonds:{deputShip:{active:true,tier:1,layers:95},sargonShip:{active:false,tier:0,layers:0},
      docShip:{active:false,tier:0,layers:0}},layers:{deputShip:95},
    find(uid){
      for(const [key,piece]of this.board)if(piece.uid===uid)return {area:'board',key,piece};
      const idx=this.hand.findIndex(p=>p.uid===uid);
      if(idx>=0)return {area:'hand',idx,piece:this.hand[idx]};
    },
    _legal:(_p,x,y)=>x>=0&&x<=5&&y>=0&&y<=5,
    _roomForOutOfRange:()=>true,
    move(uid,{row,col},dir){
      const from=this.find(uid),key=row+','+col;
      if(from.area==='hand')this.hand[from.idx]=this.board.get(key);
      else this.board.delete(from.key);
      from.piece.dir=dir;this.board.set(key,from.piece);return {ok:true};
    }
  };
}
test('Pallas targets another member, leaving existing high-bond grants intact',opts,async()=>{
  const ps=fixture({'1,1':'帕拉斯','2,1':'迷迭香','1,2':'远程'});
  ps.bonds.preciShip={active:true,tier:1,layers:476};
  assert.deepEqual(await layout(ps,'助力'),[]);
  ps.board.delete('1,2');
  assert.equal((await layout(ps,'助力')).length,1);
  assert.equal(ps.board.get('1,1').dir,'UP');
});
test('Pepe counts the rear tile and never breaks the quartet',opts,async()=>{
  const ps=fixture({'2,2':'佩佩','3,2':'鸿雪','1,2':'阿米娅','4,3':'Mon3tr','5,3':'凛御银灰'});
  ps.bonds.sargonShip={active:true,layers:99,tier:1};
  assert.deepEqual(await layout(ps,'萨尔贡'),[]);
  ps.board.delete('5,3');
  await layout(ps,'萨尔贡');
  assert.equal(ps.board.get('2,2').dir,'DOWN');
});
test('Mon3tr and Amiya both support the combat generator',opts,async()=>{
  const ps=fixture({'2,2':'阿米娅','2,5':'风絮','3,2':'纯烬艾雅法拉','5,3':'Mon3tr'});
  ps.bonds.docShip={active:true,layers:135,tier:1};
  assert.equal((await layout(ps,'聚合')).length,2);
  assert.equal(ps.board.get('2,2').dir,'UP');
  assert.equal(ps.board.get('4,3')?.id,'Mon3tr');
});
test('Roberta moves into the more populated row, subject to legal tiles',opts,async()=>{
  const ps=fixture({'2,2':'罗比菈塔','3,1':'迷迭香','3,3':'替补'});
  await layout(ps,'助力');
  assert.equal(ps.board.get('3,2')?.id,'罗比菈塔');
});
test('reserve promotion is capped at one, protects tiers and stops after R13',opts,async()=>{
  const ps=fixture({'2,1':'帕拉斯','2,2':'迷迭香','2,3':'替补'},['罗比菈塔']);
  ps.bonds.arcaneShip={active:true,tier:1,layers:450};
  assert.deepEqual(await layout(ps,'助力','field','before'),[]);
  ps.bonds.arcaneShip.layers=40;
  assert.deepEqual(await layout(ps,'助力','focus','before'),[]);
  assert.deepEqual(await layout(ps,'助力','field','before',14),[]);
  assert.equal((await layout(ps,'助力','field','before')).length,1);
  assert.equal(ps.board.get('2,3').id,'罗比菈塔');
});
test('fallback at low health, high targets, and unavailable bonds',opts,async()=>{
  const ps=fixture({'1,1':'帕拉斯','2,1':'迷迭香'});
  ps.lp=7;
  assert.deepEqual(await layout(ps,'助力'),[]);
  ps.lp=15;ps.bonds.deputShip.layers=501;
  assert.deepEqual(await layout(ps,'助力'),[]);
  ps.bonds.deputShip.layers=500;ps.m.bondPlayable=()=>false;
  assert.deepEqual(await layout(ps,'助力'),[]);
});
