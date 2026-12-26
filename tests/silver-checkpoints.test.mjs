import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';

const options={skip:!existsSync(new URL('../.runtime/engine/server/sim/dir.js',import.meta.url))};
const load=()=>import('../lib/silver-checkpoints.mjs');
const card=id=>({kind:'chess',id,uid:id});
function state(){
  return {
    lp:12,funds:11,shop:{level:4,upgradePrice:11,slots:[card('佩佩'),card('阿米娅')]},
    gd:{chess:id=>({name:id.replace(/^★/,'')}),isGolden:id=>id.startsWith('★'),
      bond:id=>({noStack:id==='special'})},
    hand:[card('阿米娅'),{...card('阿米娅'),uid:2},null],board:new Map([['10,6',card('★Mon3tr')]]),
    bonds:{skillfulShip:{active:true,layers:78},other:{active:true,layers:92},
      inactive:{active:false,layers:700},special:{active:true,layers:900}},
    completesChessMerge:id=>id==='阿米娅',_legal:()=>true
  };
}

test('a checkpoint only intercepts a redirected upgrade before a prior Pepe pair',options,async()=>{
  const {levelCheckpoint}=await load(),ps=state();
  const cands=[{act:{kind:'buy',idx:0}},{act:{kind:'level'}},{act:{kind:'buy',idx:1}}];
  const check=(best,picked,held=[],r=9)=>levelCheckpoint(r,ps,cands,[3,1,0],best,picked,{held},{x:[8,16]});
  assert.equal(check(1,1),null);
  assert.equal(check(1,0),null);
  assert.equal(check(0,1,['佩佩','阿米娅']),null);
  assert.equal(check(0,1,[],10),null);
  assert.ok(check(0,1,['佩佩']));
  assert.deepEqual(check(0,1,['阿米娅','Mon3tr']),
    {round:9,original:'buy',x:[9,12,0,11,78,92,1,1,1,2,2,1,1,4]});
  cands[0]={act:{kind:'refresh'}};
  cands.pop();
  ps.funds=14;
  assert.deepEqual(check(0,1).x,[9,12,3,11,78,92,1,0,1,2,2,0,0,4]);
});

test('boss checkpoint requires a full formation with SilverAsh behind Pepe',options,async()=>{
  const {bossCheckpoint}=await load(),ps=state();
  const court=[{full:false,behind:'凛御银灰'},{full:true,behind:'迷迭香'}];
  assert.equal(bossCheckpoint(ps,court),null);
  court.push({full:true,behind:'凛御银灰'},{full:true,behind:'凛御银灰'});
  assert.deepEqual(bossCheckpoint(ps,court),{round:14,life:12,shop:4,skill:78,formed:2});
  ps.bonds.skillfulShip.active=false;
  assert.equal(bossCheckpoint(ps,court).skill,0);
});

test('Pepe stays on the bench and cannot displace an occupant or use a blocked tile',options,async()=>{
  const {positionPepe}=await load(),ps=state(),rec={moves:[]};
  ps.move=()=>assert.fail('unexpected move');
  ps.hand.push(card('佩佩'));
  positionPepe(14,ps,rec);
  ps.board.set('10,7',ps.hand.pop());
  ps.board.set('9,7',card('凛御银灰'));
  positionPepe(14,ps,rec);
  ps._legal=()=>false;
  positionPepe(15,ps,rec);
  assert.deepEqual(rec.moves,[]);
  assert.equal(ps.board.get('9,7').id,'凛御银灰');
});

test('the two boss rounds use distinct free squares and facings',options,async()=>{
  const {positionPepe}=await load(),ps=state(),rec={moves:[]};
  const p=card('佩佩');
  ps.board.set('10,7',p);
  ps.find=()=>({key:[...ps.board].find(([,piece])=>piece===p)[0]});
  ps.move=(uid,{row,col},dir)=>{
    assert.equal(uid,p.uid);
    ps.board.delete(ps.find(uid).key);
    p.dir=dir;
    ps.board.set([row,col].join(','),p);
    return {ok:true};
  };
  positionPepe(14,ps,rec);
  positionPepe(15,ps,rec);
  assert.deepEqual(rec.moves,[['佩佩','10,7','9,7','DOWN',null],['佩佩','9,7','9,9','RIGHT',null]]);
});
