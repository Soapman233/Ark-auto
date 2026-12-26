import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const engine = new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url);
const options = {skip:!existsSync(engine)};
const card = (id,uid) => ({kind:'chess',id,uid});
const sell = uid => ({kind:'sell',uid});
const bench = uid => ({kind:'bench',uid});
const end = {kind:'end'};
const choices = (...acts) => acts.map(act=>({act}));
const field = {id:'field',name:'先锋',layers:60,deck:false};
const deck = {id:'miraShip',name:'奇迹',layers:50,deck:true};

async function fixture(disabled=[]) {
  const {computeBonds}=await import(engine);
  const records={
    field:{name:field.name,countMode:'BOARD',thresholds:[2]},
    miraShip:{name:deck.name,countMode:'BOARD_AND_DECK',thresholds:[2]}
  };
  const members={甲:['field','miraShip'],乙:['field'],丙:['miraShip'],丁:['field']};
  const baseIdOf=id=>id.replace(/金$/,'');
  const gd={
    bondIds:Object.keys(records),modeInactiveBonds:new Set(disabled),
    bond:id=>records[id],chess:id=>({name:id,bonds:members[baseIdOf(id)]}),
    baseIdOf,isGolden:id=>id.endsWith('金')
  };
  const ps={
    gd,lp:9,funds:4,layers:{field:60,miraShip:50},
    board:new Map([['1,1',card('甲金',1)],['1,2',card('乙',2)]]),
    hand:[null,card('丙',3),null],temp:[card('甲',4)],
    find(uid) {
      for(const [key,piece] of this.board) if(piece.uid===uid) return {area:'board',key,piece};
      for(const area of ['hand','temp']) {
        const idx=this[area].findIndex(p=>p?.uid===uid);
        if(idx>=0) return {area,idx,piece:this[area][idx]};
      }
    },
    activatedLayers() {
      return Object.values(this.bonds).reduce((sum,b)=>sum+(b.active?b.layers:0),0);
    }
  };
  ps.bonds=computeBonds(gd,ps);
  return ps;
}

test('selling loses both bonds, benching preserves the deck bond without changing the player',options,async()=>{
  const {removalRisk}=await import('../lib/bond-guard.mjs');
  const ps=await fixture();
  const snapshot=()=>[ps.board,ps.hand,ps.temp,ps.bonds,ps.layers];
  const original=structuredClone(snapshot());
  const sale=removalRisk(ps,sell(1));
  assert.deepEqual(sale.lost,[field,deck]);
  assert.equal(sale.board.has('1,1'),false);
  const move=removalRisk(ps,bench(1));
  assert.deepEqual(move.lost,[field]);
  assert.ok(move.hand.some(p=>p?.uid===1));
  assert.deepEqual(snapshot(),original);
  ps.hand=[card('丁',5),card('丙',3),card('乙',6)];
  assert.equal(removalRisk(ps,bench(1)),null);
});

test('regular hand sales count distinct base IDs and ignore items and overflow',options,async()=>{
  const {removalRisk}=await import('../lib/bond-guard.mjs');
  const ps=await fixture();
  ps.hand[0]=card('甲',5);
  ps.hand[2]={kind:'item',id:'丙',uid:6};
  ps.temp.push(card('丙',7));
  assert.deepEqual(removalRisk(ps,sell(3)).lost,[deck]);
  for(const act of [sell(4),sell(5),sell(6),sell(7),sell(99),bench(3),end])
    assert.equal(removalRisk(ps,act),null);
  ps.hand[2]=card('丙金',8);
  assert.equal(removalRisk(ps,sell(3)),null);
});

test('substitutes must restore every lost bond and exclude overflow and the benched card',options,async()=>{
  const {guardDecision,guardFeatures}=await import('../lib/bond-guard.mjs');
  const ps=await fixture();
  ps.hand[0]=card('丁',5);
  const preview=act=>guardDecision(14,ps,choices(act,end),[5,3],0);
  const sale=preview(sell(1));
  assert.deepEqual(sale.x,[14,9,4,1,110,2,110,2,1,0,1,1,0,0,1,2]);
  assert.equal(sale.x.length,guardFeatures.length);
  assert.deepEqual(preview(bench(1)).x,[14,9,4,1,110,2,60,1,0,1,1,1,0,1,1,2]);
  assert.deepEqual(preview(sell(3)).x,[14,9,4,1,110,2,50,1,1,0,0,0,0,0,1,2]);
});

test('disabled bonds and bonds below the layer floor do not trigger protection',options,async()=>{
  const {removalRisk}=await import('../lib/bond-guard.mjs');
  const ps=await fixture(['miraShip']);
  assert.equal(removalRisk(ps,sell(3)),null);
  assert.deepEqual(removalRisk(ps,sell(1),60).lost,[field]);
  assert.equal(removalRisk(ps,sell(1),61),null);
  assert.equal(removalRisk(await fixture(),sell(3),51),null);
});

test('guard applies only in rounds 13 through 15 outside offers and for the requested bonds',options,async()=>{
  const {guardDecision}=await import('../lib/bond-guard.mjs');
  const ps=await fixture();
  const actions=choices(sell(3),sell(1),end,{kind:'refresh'});
  const decide=(round,ids)=>guardDecision(round,ps,actions,[6,5,2,4],0,50,ids);
  for(const round of [12,16]) assert.equal(decide(round),null);
  for(const ids of [[],['field']]) assert.equal(decide(14,ids),null);
  for(const round of [13,14,15]) {
    const result=decide(round,['miraShip']);
    assert.equal(result.alternative,3);
    assert.equal(result.replacement,'refresh');
    assert.equal(result.area,'hand');
    assert.deepEqual(result.lost,[deck]);
  }
  assert.equal(guardDecision(15,ps,choices(sell(3),sell(2)),[5,2],0),null);
  assert.equal(guardDecision(15,ps,actions,[1,2,4,3],2),null);
  ps.offers=[{}];
  assert.equal(decide(15),null);
});

test('hand scope only revisits a regular bench sale before the hidden round',options,async()=>{
  const {guardDecision}=await import('../lib/bond-guard.mjs');
  const ps=await fixture();
  const pick=(round,act)=>guardDecision(round,ps,choices(act,end),[5,3],0,50,null,'hand');
  for(const round of [13,14]) {
    assert.equal(pick(round,sell(3)).card,'丙');
    for(const act of [sell(1),bench(1),sell(4)]) assert.equal(pick(round,act),null);
  }
  for(const round of [12,15]) assert.equal(pick(round,sell(3)),null);
});
