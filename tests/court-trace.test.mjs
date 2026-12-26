import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {startCourtTrace} from '../lib/court-trace.mjs';

const engine=new URL('../.runtime/engine/server/sim/Battle.js',import.meta.url);
const options={skip:!existsSync(engine)};

async function fixture(round=12,fieldId='n:local'){
  const {Battle}=await import(engine);
  const player={bonds:{preciShip:{layers:992}}};
  const summary={layerGains:{}};
  // Real Battle.addLayers and real cap ledger, without running a match.
  const battle=Object.assign(Object.create(Battle.prototype),{
    round,fieldId,opts:{},flags:{layerGainsEnabled:true},data:{rawBond:()=>({name:'精准'})},
    _pp:()=>summary,getPlayer:()=>player,_sourceTile:()=>null,_ev(){},
    _hooks:{layerGain:true},emit(kind,ctx){if(kind==='layerGain')ctx.n++;}
  });
  return {battle,player,summary};
}

test('court receipts use settled amounts and distinguish rear, self and other grants on a shared bond',options,async t=>{
  const {gainLayers}=await import('../.runtime/engine/server/sim/content/support/index.js');
  const {Battle}=await import(engine);
  const original=Battle.prototype.addLayers;
  const trace=await startCourtTrace();
  t.after(()=>trace.stop());
  const {battle,player,summary}=await fixture();
  const source={id:7,kind:'op',name:'佩佩',def:{golden:true}};
  const pay=key=>gainLayers(battle,{bonds:['preciShip'],playerId:'local',n:2,source,requireActive:false,
    reason:'garrison',cap:18,capKey:'gar:garrison_'+key+'_b:7'});
  trace.setRound(12);
  assert.equal(pay(49),3);
  assert.equal(pay(143),3);
  assert.equal(pay(237),1);
  assert.equal(pay(237),0);
  assert.equal(player.bonds.preciShip.layers,999);
  assert.deepEqual(summary.layerGains,{preciShip:7});
  assert.deepEqual(trace.stop(),{12:{all:{精准:7},pepe:{精准:7},self:{精准:3},rear:{精准:1},other:{精准:3}}});
  assert.equal(Battle.prototype.addLayers,original);
});

test('ignore previews and other rounds, preserve all live boss and hidden gains, and restore once',options,async t=>{
  const trace=await startCourtTrace();
  t.after(()=>trace.stop());
  await assert.rejects(startCourtTrace(),/已有/);
  const pay=async (r,id,quiet=false)=>{
    const {battle}=await fixture(r,id);
    battle.opts.quiet=quiet;
    assert.equal(battle.addLayers('local','preciShip',1),2);
  };
  trace.setRound(13);
  await pay(13,'r:local');
  await pay(13,'n:local',true);
  await pay(12,'n:local');
  trace.setRound(14);
  await pay(14,'rb:local');
  await pay(14,'b1');
  trace.setRound(15);
  await pay(15,'b1');
  trace.setRound(15);
  const result=trace.stop();
  assert.deepEqual(result[13].all,{});
  for(const r of [14,15]){
    assert.deepEqual(result[r].all,{精准:2});
    assert.deepEqual(result[r].pepe,{});
  }
  const next=await startCourtTrace();
  t.after(()=>next.stop());
  trace.stop();
  next.setRound(1);
  await pay(1,'n:local');
  assert.deepEqual(next.stop()[1].all,{精准:2});
});

test('a rear grant is recorded only when the active operator receives it, including at round end',options,async t=>{
  const {grantBondRange}=await import('../.runtime/engine/server/sim/content/garrisons/regulation.js');
  const {battle,player}=await fixture();
  const trace=await startCourtTrace();
  t.after(()=>trace.stop());
  trace.setRound(12);
  const unit={kind:'op',side:'ally',ownerId:'local',alive:true,deployed:true,tileR:11,tileC:4,dir:'RIGHT',
    id:1,name:'佩佩',def:{golden:false}};
  const receiver={...unit,id:2,name:'霍尔海雅',tileC:3,def:{bonds:['preciShip']}};
  battle.allyUnits=[unit,receiver];
  const pay=()=>grantBondRange(battle,{unit,cap:9,capKey:'gar:garrison_237_a:1',
    bb:{bond_add_count:1},bbStr:{bond_range_id:'b-4',bond_type:'bond_allinrange'}});
  assert.equal(pay(),0);
  player.bonds.preciShip.active=true;
  receiver.tileC=5;
  assert.equal(pay(),0);
  receiver.tileC=3;
  assert.equal(pay(),2);
  trace.setRound(13);
  const rounds=trace.stop();
  assert.deepEqual(rounds[12].rear,{精准:2});
  assert.deepEqual(rounds[13].all,{});
});
