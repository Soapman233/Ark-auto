import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {getVersionData} from '../.runtime/engine/server/data.js';
import {GameData} from '../.runtime/engine/server/match/gamedata.js';
import {computeBonds} from '../.runtime/engine/server/match/bondsMeta.js';
import {version} from '../lib/study.mjs';
import {buildProposal} from '../lib/lineup-build.mjs';

const catalog=JSON.parse(readFileSync(new URL('../client/data/styles.json',import.meta.url),'utf8'));
const styles=Object.fromEntries(catalog.map(s=>[s.id,s]));
const gd=new GameData(getVersionData(version),'mode_single_20');
const names=new Map(gd.visibleChess.map(id=>[gd.chess(id).name,id]));
function piece(n){
  const id=names.get(n);
  assert.ok(id,n);
  return {kind:'chess',id,uid:'uid-'+n,items:[],sold:false};
}
function make(id,board=[],hand=[],slots=[]){
  const m={round:8,bondPlayable:()=>true};
  const ps={gd,m,lp:15,funds:12,deployCap:10,deployCount:board.length,
    board:new Map(board.map((n,i)=>['10,'+(i+2),piece(n)])),
    hand:hand.map(piece).concat([null,null]),shop:{level:5,slots:slots.map(piece),upgradePrice:4},
    layers:{},_legal(){this.localCache=true;return true;},completesChessMerge:()=>false,
    priceOf:p=>gd.chess(p.id).price};
  ps.bonds=computeBonds(gd,ps);
  const ctx={formed:false,peakCore:0,sold:new Set()};
  function pick(...actions){
    return buildProposal(styles[id],m,ps,actions.map(act=>({act})),actions.map((_,i)=>-i),0,ctx);
  }
  return {ps,m,ctx,pick};
}
const end={kind:'end'},level={kind:'level'},buy={kind:'buy',idx:0};
const field=n=>({kind:'field',uid:piece(n).uid});

const missing={
  xiexu:[['拉普兰德','复奏','奥斯塔','角峰','雪猎'],'耶拉'],
  sargon:[['佩佩','森蚺','陨星'],'卡涅利安'],
  leithanien:[['折光','车尔尼','空弦'],'纯烬艾雅法拉'],
  siracusa:[['拉普兰德','奥斯塔'],'忍冬'],
  kjerag:[['角峰','耶拉'],'雪猎'],
  ursus:[['真理','奥尔佳','冻河','角峰','雪猎'],'初雪'],
  precision:[['雪猎','拉普兰德','复奏'],'伺夜'],
  assist:[['白铁','佩佩'],'帕拉斯'],
  victoria:[['水灯心','凯瑟琳','白铁','慕斯','烛煌','陨星','角峰'],'涤火杰西卡'],
  iberia:[['蓝毒','深靛','卡达'],'棘刺'],
  yan:[['仇白','黍'],'拜松']
};
for(const [id,[board,n]] of Object.entries(missing)){
  test(id+' 只在合法空位补成型成员，允许核心名单以外的搭档',()=>{
    const {pick,ps}=make(id,board,[n]);
    const snapshot=JSON.stringify([ps.hand,[...ps.board],ps.bonds]);
    const got=pick(end,field(n));
    assert.equal(got?.i,1);
    assert.match(got.reason,/上场成型/);
    assert.equal(ps.localCache,undefined);
    assert.equal(JSON.stringify([ps.hand,[...ps.board],ps.bonds]),snapshot);
    ps._legal=()=>false;
    assert.equal(pick(end,field(n)),null);
    ps._legal=()=>true;ps.deployCap=ps.deployCount;
    assert.equal(pick(end,field(n)),null);
  });
}
test('四合院从晋升奖励补缺件，不放弃已可合成的牌',()=>{
  const {ps,pick}=make('court',['佩佩']);
  ps.offers=[{slots:[piece('黍'),piece('阿米娅')]}];
  const old={kind:'offer',idx:0},alt={kind:'offer',idx:1};
  assert.match(pick(old,alt).reason,/晋升奖励/);
  ps.completesChessMerge=id=>id===names.get('黍');
  assert.equal(pick(old,alt),null);
  ps.completesChessMerge=()=>false;
  ps.offers[0].slots[1].sold=true;
  assert.equal(pick(old,alt),null);
});
test('四合院升五仅在仍能刷新再买一名核心时考虑',()=>{
  const {ps,pick}=make('court',['佩佩']);
  ps.shop.level=4;ps.funds=8;
  assert.equal(pick(end,level),null);
  ps.funds++;
  assert.equal(pick(end,level).i,1);
  ps.shop.frozen=true;
  assert.equal(pick(end,level),null);
});
test('远见可用手牌成型，满手和已售不抢买',()=>{
  const {ps,ctx,pick}=make('vision',[],['空弦'],['凯瑟琳']);
  ps.deployCap=0;
  assert.match(pick(end,buy).reason,/补齐远见/);
  ctx.sold.add(gd.baseIdOf(names.get('凯瑟琳')));
  assert.equal(pick(end,buy),null);
  ctx.sold.clear();ps.hand.fill(piece('空弦'));
  assert.equal(pick(end,buy),null);
});
test('二本谢叙只有可见缺件和健康血线才暂缓升本',()=>{
  const {ps,m,ctx,pick}=make('xiexu',['角峰'],[],['复奏']);
  ps.shop.level=2;m.round=4;
  assert.equal(pick(level,{kind:'refresh'}),null);
  assert.match(pick(level,buy).reason,/二本/);
  ps.lp=8;assert.equal(pick(level,buy),null);
  ps.lp=15;ctx.formed=true;assert.equal(pick(level,buy),null);
  ctx.formed=false;m.round=7;assert.equal(pick(level,buy),null);
});
test('不追研究项、已禁用的主盟约或原本已会买的核心',()=>{
  for(const id of ['meter','limit'])assert.equal(make(id,[],[],['佩佩']).pick(end,buy),null);
  const {m,pick}=make('vision',[],['空弦'],['凯瑟琳','纯烬艾雅法拉']);
  assert.equal(pick(buy,{kind:'buy',idx:1}),null);
  m.bondPlayable=()=>false;
  assert.equal(pick(end,buy),null);
});
