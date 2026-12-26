import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {version} from '../lib/study.mjs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const {choices}=opts.skip?{}:await import('../lib/brick-choices.mjs');
const {GameData}=opts.skip?{}:await import('../.runtime/engine/server/match/gamedata.js');
const {getVersionData}=opts.skip?{}:await import('../.runtime/engine/server/data.js');
const {computeBonds}=opts.skip?{}:await import('../.runtime/engine/server/match/bondsMeta.js');
const gd=opts.skip?null:new GameData(getVersionData(version),'mode_single_20');
const ids=new Map(gd?.visibleChess.map(id=>[gd.chess(id).name,id]));

function setup(units){
  let uid=0;
  const card=n=>{
    const base=ids.get(n.replace(/^★/,''));
    assert.ok(base,n);
    return {kind:'chess',id:n.startsWith('★')?gd.chess(base).goldenId:base,uid:++uid,items:[]};
  };
  const m={bondPlayable:()=>true,chessExcluded:()=>false};
  const ps={gd,m,lp:20,funds:9,hand:[null,null,null],temp:[],layers:{},
    board:new Map(units.map((n,i)=>['9,'+(i+2),card(n)])),
    shop:{slots:[],level:5,refreshPrice:1,upgradePrice:7},
    deployCap:8,get deployCount(){return this.board.size;},
    get bonds(){return computeBonds(gd,this);},
    _legal:()=>true,priceOf:p=>gd.chess(p.id).price,
    find(uid){
      for(const [key,piece] of this.board)if(piece.uid===uid)return {area:'board',key,piece};
      const piece=this.hand.find(p=>p?.uid===uid);
      if(piece)return {area:'hand',piece};
    }
  };
  function pick(...acts){
    const cands=acts.map(a=>({act:typeof a==='string'?{kind:a}:a}));
    const logits=cands.map((_,i)=>-i);
    const snapshot=()=>structuredClone([ps.board,ps.hand,ps.shop,ps.layers,ps.funds,cands,logits]);
    const before=snapshot();
    const list=choices(10,m,ps,cands,logits,0,Object.freeze({}));
    assert.deepEqual(snapshot(),before);
    for(const q of list){
      assert.ok(q.i>0&&q.i<cands.length);
      assert.ok(Number.isFinite(q.score)&&q.score>=0&&q.score<=10);
    }
    return list;
  }
  return {ps,card,pick};
}
const buy={kind:'buy',idx:0};
const trio=['卡达','霍尔海雅','夜莺'];
const line=['卡达','异客','佩佩','霍尔海雅'];

test('one card can close the same two gaps across unrelated formations',opts,()=>{
  for(const units of [trio,['风絮','仇白','余']]){
    const {ps,card,pick}=setup(units);
    ps.shop.slots.push(card('华法琳'));
    const [q]=pick('refresh',buy);
    assert.equal(q.kind,'bridge');
    assert.deepEqual(q.opened.sort(),['灵巧','聚合'].sort());
    assert.equal(q.card,'华法琳');
    assert.deepEqual(q.saved,[]);
    assert.deepEqual(pick('level',buy),[]);
    ps.funds=10;
    assert.equal(pick('level',buy).length,1);
    ps.hand[0]=card('华法琳');
    assert.deepEqual(pick('refresh',buy),[]);
    assert.equal(pick('end',{kind:'field',uid:ps.hand[0].uid})[0].card,'华法琳');
  }
});

test('guard filters hidden, sold, duplicate, illegal and unaffordable candidates',opts,()=>{
  for(const change of [
    ps=>ps.lp=9,ps=>ps.shop.level=2,ps=>ps.offers=[{}],ps=>ps.shop.slots[0].sold=true,
    ps=>ps.funds=2,ps=>ps._legal=()=>false,ps=>ps.m.bondPlayable=()=>false,
    ps=>ps.m.chessExcluded=()=>true,(ps,card)=>ps.hand.fill(card('余')),
    (ps,card)=>ps.temp.push(card('★华法琳'))
  ]){
    const {ps,card,pick}=setup(trio);
    ps.shop.slots.push(card('华法琳'));
    change(ps,card);
    assert.deepEqual(pick('refresh',buy),[]);
  }
});

test('a full board needs an available legal bench move preserving every active tier',opts,()=>{
  const {ps,card,pick}=setup([...trio,'灰喉','折光','夏栎']);
  ps.shop.slots.push(card('华法琳'));
  ps.deployCap=ps.board.size;
  const bench=uid=>({kind:'bench',uid});
  assert.equal(ps.bonds.preciShip.tier,2);
  assert.deepEqual(pick('refresh',buy),[]);
  assert.deepEqual(pick('refresh',buy,bench(4)),[]);
  assert.equal(pick('refresh',buy,bench(6))[0].i,1);
  ps._legal=()=>false;
  assert.deepEqual(pick('refresh',buy,bench(6)),[]);
});

test('the same sniper can open or preserve both Sargon and precision',opts,()=>{
  const {ps,card,pick}=setup(line);
  ps.layers={sargonShip:180,preciShip:220,arcaneShip:201};
  ps.m.arkLastRound={bonds:{精准:220},before:{bonds:{精准:173}}};
  const p=ps.shop.slots[0]=card('鸿雪');
  const [q]=pick('refresh',buy);
  assert.deepEqual(q.opened,['精准','萨尔贡']);
  assert.equal(q.target,'精准');
  assert.equal(q.layers,220);
  assert.equal(q.gain,47);
  ps.shop.slots=[];
  ps.board.set('9,6',p);
  const sell={kind:'sell',uid:p.uid};
  const [keep]=pick(sell,'refresh','end');
  assert.equal(keep.kind,'protect');
  assert.equal(keep.i,1);
  assert.deepEqual(keep.saved,q.opened);
  const [downgrade]=pick({kind:'bench',uid:4},'end');
  assert.deepEqual(downgrade.saved,['精准','奥术']);
  ps.board.set('9,7',card('鸿雪'));
  assert.deepEqual(pick(sell,'end'),[]);
});

test('count hand membership for selling versus benching a deck bond',opts,()=>{
  const {ps,card,pick}=setup(['空弦','黍']);
  ps.layers.visiShip=212;
  assert.deepEqual(pick({kind:'bench',uid:1},'end'),[]);
  ps.hand[0]=card('空弦');
  ps.board.delete('9,2');
  const [q]=pick({kind:'sell',uid:ps.hand[0].uid},'end');
  assert.deepEqual(q.saved,['远见']);
});

test('keep unique court and double elite supports even when the visible tier survives',opts,()=>{
  for(const [units,target] of [[['阿米娅','佩佩','Mon3tr','凛御银灰'],'灵巧'],[['★帕拉斯','★帕拉斯','迷迭香'],'助力']]){
    const {pick}=setup(units);
    const [q]=pick({kind:'bench',uid:1},'end');
    assert.equal(q.target,target);
    assert.deepEqual(q.saved,[]);
  }
});
