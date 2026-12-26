import {test} from 'node:test';
import assert from 'node:assert/strict';
import {pallas,pallasFeatures} from '../lib/eleven-pallas.mjs';

const chess=id=>({kind:'chess',id});
function fixture(){
  const m={bondPlayable:id=>id==='deputShip',arkLastRound:{bonds:{助力:183},before:{bonds:{助力:183}}}};
  const board=new Map(['★帕拉斯','帕拉斯','迷迭香','★华法琳','★空弦'].map((n,i)=>[i,chess(n)]));
  const ps={board,hand:[null,null],temp:[],lp:17,funds:14,
    shop:{level:5,slots:[],upgradePrice:10,refreshPrice:1},
    bonds:{deputShip:{layers:189,count:2,active:true},preciShip:{layers:230,active:true}},
    gd:{isGolden:id=>id.startsWith('★'),chess:id=>({name:id.replace('★','')}),bond:()=>({})},
    allChess(){return [...board.values(),...this.hand,...this.temp].filter(p=>p?.kind==='chess');},
    priceOf:s=>s.price??4,
    completesChessMerge(id){return this.allChess().filter(p=>p.id===id).length>=2;}
  };
  const cands=['refresh','end','level','buy','buy'].map((kind,i)=>({act:{kind,idx:i-3}}));
  const pick=(r=12,best=0)=>pallas(r,m,ps,cands,[10,2,.2,8,7],best);
  return {ps,m,cands,pick};
}

test('a five-tier board with a second Pallas in progress can go to six with 14 gold',()=>{
  const {ps,pick}=fixture();
  const choice=pick();
  assert.equal(choice.target,'助力');
  assert.equal(choice.i,2);
  assert.deepEqual(choice.detail,{from:'refresh',to:'level',level:5,cost:10,card:null,
    merge:false,pallas:2,goldenPallas:1,rosmontis:1});
  assert.equal(choice.x.length,pallasFeatures.length);
  assert.ok(choice.x.every(Number.isFinite));
  assert.equal(new Set(pallasFeatures).size,choice.x.length);
  assert.equal(choice.x[pallasFeatures.indexOf('reserve')],3);
  assert.equal(choice.x[pallasFeatures.indexOf('lead')],-41);
  assert.equal(ps.funds,14);
  assert.equal(ps.shop.level,5);
});

test('a roll and three gold must remain, never invent a level that is missing',()=>{
  const {ps,pick,cands}=fixture();
  ps.funds=13;
  assert.equal(pick(),null);
  ps.shop.freeRefreshes=1;
  assert.equal(pick(13,1).i,2);
  cands.splice(2,1);
  assert.equal(pick(),null);
});

test('a shop merge counts temporary pieces separately from elite and field copies',()=>{
  const {ps,pick}=fixture();
  ps.temp.push(chess('帕拉斯'));
  ps.shop.slots=[chess('帕拉斯')];
  const q=pick(12,2);
  assert.equal(q.i,3);
  assert.equal(q.detail.merge,true);
  assert.equal(q.detail.pallas,3);
  assert.equal(q.x[pallasFeatures.indexOf('fieldPallas')],2);
  assert.equal(q.x[pallasFeatures.indexOf('fieldGoldenPallas')],1);
  ps.hand=[chess('空弦')];
  assert.equal(pick(),null);
});

test('prefer a second ordinary copy over rolling, stop once two elites are owned',()=>{
  const {ps,pick}=fixture();
  ps.shop.slots=[chess('帕拉斯')];
  const q=pick();
  assert.equal(q.i,3);
  assert.equal(q.detail.merge,false);
  assert.equal(q.x[pallasFeatures.indexOf('secondCopy')],1);
  ps.temp.push(chess('★帕拉斯'));
  assert.equal(pick(),null);
});

test('do not discard an immediate merge, a visible support, or an existing purchase',()=>{
  const {ps,pick}=fixture();
  ps.shop.slots=[chess('罗比菈塔')];
  assert.equal(pick(),null);
  ps.shop.slots=[chess('卡达'),chess('帕拉斯')];
  ps.temp.push(chess('卡达'),chess('卡达'));
  assert.equal(pick(),null);
  assert.equal(pick(12,3),null);
  ps.temp=[];
  ps.shop.slots[1].sold=true;
  assert.equal(pick().detail.to,'level');
});

test('early four-tier windows, eligibility, low life and offers',()=>{
  const {ps,pick,m}=fixture();
  ps.shop.level=4;
  assert.equal(pick(9).i,2);
  for(const r of [8,14])assert.equal(pick(r),null);
  ps.lp=11;
  assert.equal(pick(),null);
  ps.lp=18;
  ps.bonds.deputShip.layers=501;
  assert.equal(pick(),null);
  ps.bonds.deputShip.layers=500;
  assert.equal(pick().i,2);
  ps.offers=[{}];
  assert.equal(pick(),null);
  ps.offers=[];
  m.bondPlayable=()=>false;
  assert.equal(pick(),null);
});
