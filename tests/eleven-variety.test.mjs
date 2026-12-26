import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const load=()=>import('../lib/eleven-variety.mjs');
const bonds={docShip:'聚合',lethaniaShip:'莱塔尼亚',arcaneShip:'奥术',swiftShip:'迅捷',
  iberiaShip:'伊比利亚',kjeragShip:'谢拉格',siracusaShip:'叙拉古',yanShip:'炎',miraShip:'奇迹',
  preciShip:'精准',deputShip:'助力',emptyShip:'协防干员'};
const tags={纯烬艾雅法拉:['docShip','lethaniaShip'],黑键:['lethaniaShip'],迷迭香:['preciShip','deputShip'],
  空弦:['preciShip'],帕拉斯:['deputShip'],青枳:['swiftShip'],霍尔海雅:['arcaneShip','preciShip'],辅助:['emptyShip']};
function fixture(){
  const gd={chess:id=>({name:id,bonds:tags[id]??[]}),isGolden:()=>false,
    bond:id=>({name:bonds[id],noStack:id==='emptyShip'}),item:id=>({name:id})};
  const m={bondPlayable:()=>true,disabledBonds:[],arkLastRound:{bonds:{聚合:132},before:{bonds:{聚合:110}}}};
  const board=new Map(),ps={gd,board,m,lp:15,funds:7,hand:[null,null],shop:{level:4,slots:[]},
    priceOf:()=>4,completesChessMerge:()=>false,bonds:{},_legal:()=>true,_roomForOutOfRange:()=>true,
    find(uid){
      for(const [key,piece] of board)if(piece.uid===uid)return {piece,key};
    },
    move(uid,{row,col},dir){
      const at=this.find(uid);
      assert.equal(at.key,row+','+col);
      at.piece.dir=dir;
      return {ok:true};
    }};
  let serial=0;
  const set=(id,layers=120)=>ps.bonds[id]={active:true,layers,count:3};
  const put=(id,key,dir='RIGHT')=>{
    const unit={id,kind:'chess',uid:++serial,dir};
    if(key)board.set(key,unit);
    return unit;
  };
  return {ps,m,set,put};
}

test('one affordable visible buy is available for each of nine routes',opts,async()=>{
  const {variety,varietyFeatures}=await load();
  await import('../.runtime/engine/tools/versions/runtime.mjs');
  const {version}=await import('../lib/study.mjs');
  const data=(await import('../.runtime/engine/server/data.js')).getVersionData(version);
  const cases={docShip:'纯烬艾雅法拉',lethaniaShip:'黑键',arcaneShip:'溯光星源',swiftShip:'引星棘刺',
    iberiaShip:'棘刺',kjeragShip:'圣聆初雪',siracusaShip:'荒芜拉普兰德',yanShip:'夕',miraShip:'遥'};
  for(const [id,card] of Object.entries(cases)){
    const {ps,m,set,put}=fixture();
    const unit=Object.values(data.chess).find(p=>p.name===card&&!p.isGolden);
    assert.ok(unit.bonds.includes(id));
    ps.gd.chess=()=>unit;
    set(id,180);
    m.disabledBonds.push(id);
    ps.shop.slots.push(put(card));
    const a=variety(10,m,ps,[{act:{kind:'refresh'}},{act:{kind:'buy',idx:0}}],[45,0],0);
    assert.equal(a.target,bonds[id]);
    assert.equal(a.i,1);
    assert.equal(a.detail.to,card);
    assert.equal(a.x.length,varietyFeatures.length);
    assert.ok(a.x.every(Number.isFinite));
    assert.equal(a.x[varietyFeatures.indexOf('gap')],10);
    assert.equal(a.x[varietyFeatures.indexOf('listed')],1);
    assert.equal(a.x[varietyFeatures.indexOf(a.target)],1);
  }
});

test('buy skips disabled, low-life, sold and expensive cards and preserves other decisions',opts,async()=>{
  const {variety}=await load(),{ps,m,set,put}=fixture();
  set('lethaniaShip',500);
  const slot=put('黑键');
  ps.shop.slots.push(slot);
  const pick=(r=11,kind='end')=>variety(r,m,ps,[{act:{kind}},{act:{kind:'buy',idx:0}}],[2,1],0);
  assert.equal(pick().target,'莱塔尼亚');
  for(const r of [7,13,15])assert.equal(pick(r),null);
  assert.equal(pick(10,'level'),null);
  m.bondPlayable=()=>false;
  assert.equal(pick(),null);
  m.bondPlayable=()=>true;
  set('lethaniaShip',501);
  assert.equal(pick(),null);
  set('lethaniaShip',200);
  ps.lp=12;
  assert.equal(pick(),null);
  ps.lp=13;
  slot.sold=true;
  assert.equal(pick(),null);
  slot.sold=false;
  ps.funds=6;
  assert.equal(pick(),null);
  ps.completesChessMerge=()=>true;
  assert.equal(pick().detail.merge,true);
  ps.funds=3;
  assert.equal(pick(),null);
});

test('redirect only the same item towards a deployed recipient retaining established bonds',opts,async()=>{
  const {variety,varietyFeatures}=await load(),{ps,m,set,put}=fixture();
  set('docShip',132);set('lethaniaShip',140);set('preciShip',550);
  const original=put('黑键','1,1'),recipient=put('纯烬艾雅法拉','2,1');
  const item={kind:'item',uid:42,id:'随身身份牌'};
  ps.itemCards=()=>[item];
  const acts=[original,recipient,recipient].map((p,i)=>({act:{kind:'equip',item:i===1?41:42,target:p.uid}}));
  const pick=()=>variety(14,m,ps,acts,[5,9,1],0);
  const a=pick();
  assert.equal(a.i,2);
  assert.equal(a.target,'聚合');
  assert.equal(a.x[varietyFeatures.indexOf('lastCombat')],22);
  assert.deepEqual(a.detail,{round:14,from:'黑键',to:'纯烬艾雅法拉',item:item.id,merge:false});
  original.id='空弦';
  assert.equal(pick(),null);
  original.id='黑键';
  item.id='拟态物质';
  assert.equal(pick(),null);
  item.id='卫戍推荐信';
  ps.board.delete('2,1');
  ps.hand[0]=recipient;
  assert.equal(pick(),null);
});

test('a rotation must keep the previous activated recipient bonds and stay on the same cell',opts,async()=>{
  const {varietyLayout}=await load(),{ps,m,set,put}=fixture();
  set('docShip',251);set('lethaniaShip',360);set('preciShip',600);
  const p=put('帕拉斯','2,2'),old=put('迷迭香','2,3');
  put('纯烬艾雅法拉','3,2');
  const rec={moves:[]},turn=()=>varietyLayout('after',12,m,ps,rec,'聚合');
  turn();
  assert.equal(p.dir,'RIGHT');
  old.id='黑键';
  ps._roomForOutOfRange=()=>false;
  turn();
  assert.equal(p.dir,'RIGHT');
  ps._roomForOutOfRange=()=>true;
  turn();
  assert.equal(p.dir,'UP');
  turn();
  assert.deepEqual(rec.moves,[['帕拉斯','2,2','2,2','UP',null]]);
});

test('rear grants use the opposite direction, skip the final prep and preserve the quartet',opts,async()=>{
  const {varietyLayout}=await load(),{ps,m,set,put}=fixture(),rec={moves:[]};
  set('arcaneShip',250);
  const p=put('青枳','2,2');
  put('霍尔海雅','3,2');
  const turn=r=>varietyLayout('after',r,m,ps,rec,'奥术');
  turn(15);
  assert.equal(p.dir,'RIGHT');
  turn(14);
  assert.equal(p.dir,'DOWN');
  p.dir='LEFT';
  for(const [i,n] of ['佩佩','凛御银灰','阿米娅','Mon3tr'].entries())put(n,'5,'+i);
  turn(14);
  assert.equal(p.dir,'LEFT');
});
