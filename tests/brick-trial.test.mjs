import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {features} from '../lib/brick-policy.mjs';

const opts={skip:!existsSync(new URL('../.runtime/engine/server/match/bondsMeta.js',import.meta.url))};
const {controller,pairedTrial}=opts.skip?{}:await import('../lib/brick-trial.mjs');
const buy=(card='华法琳',i=1)=>({kind:'bridge',i,card,target:'聚合',layers:0,gain:0,
  opened:['灵巧','聚合'],saved:[],score:5});
const keep=()=>({kind:'protect',i:1,card:'鸿雪',target:'萨尔贡',layers:210,gain:30,
  opened:[],saved:['萨尔贡','精准'],score:7});
const unit=id=>({kind:'chess',id});
function state(){
  return {lp:20,funds:10,shop:{level:4,upgradePrice:5},board:new Map(),hand:[null,null],
    deployCap:8,get deployCount(){return this.board.size;},bonds:{},
    gd:{chess:id=>({name:id,bonds:id==='鸿雪'?['sargonShip']:[]}),isGolden:()=>false}};
}
function pick(ctrl,ps,r,...kinds){
  return ctrl.pick(r,{},ps,kinds.map(kind=>({act:{kind}})),kinds.map((_,i)=>-i),0,{});
}
const feature=(event,key)=>event.x[features.indexOf(key)];

test('relay only acts in a later round and recomputes its proposal on the new board',opts,()=>{
  for(const relay of [true,false]){
    const ps=state(),points={},calls=[];
    const ctrl=controller({force:'bridge',relay},points,(r,m,player)=>{
      calls.push(r);
      return player.board.has('9,3')?[keep()]:[buy()];
    });
    assert.equal(pick(ctrl,ps,6,'refresh','buy'),1);
    ps.board.set('9,3',unit('鸿雪'));
    ps.funds=3;
    ps.bonds.sargonShip={active:true,layers:210};
    assert.equal(pick(ctrl,ps,6,'sell','end'),0);
    assert.equal(points.brick.next,undefined);
    assert.equal(pick(ctrl,ps,8,'sell','end'),Number(relay));
    const next=points.brick.next;
    assert.equal(next.kind,'protect');
    assert.equal(next.r,8);
    assert.equal(next.step,3);
    assert.equal(feature(next,'funds'),3);
    assert.equal(feature(next,'peak'),210);
    assert.equal(feature(next,'elapsed'),2);
    assert.equal(feature(next,'cardChanged'),1);
    assert.equal(feature(next,'targetChanged'),1);
    assert.equal(pick(ctrl,ps,9,'sell','end'),0);
    assert.deepEqual(calls,[6,8]);
    assert.equal(points.brick.moves.length,relay?2:1);
    assert.equal(points.brick.moves[0].card,'华法琳');
    assert.equal(feature(points.brick.moves[0],'funds'),10);
    if(relay)assert.deepEqual(points.brick.moves[1],next);
  }
});

test('a repeated purchase is skipped without consuming the second decision',opts,()=>{
  const ps=state(),points={};
  const ctrl=controller({force:'bridge',relay:true},points,r=>r===9?[buy(),buy('莎草',2)]:[buy()]);
  assert.equal(pick(ctrl,ps,7,'refresh','buy'),1);
  assert.equal(pick(ctrl,ps,8,'refresh','buy'),0);
  assert.equal(points.brick.next,undefined);
  assert.equal(pick(ctrl,ps,9,'refresh','buy','buy'),2);
  assert.deepEqual(points.brick.moves.map(q=>q.card),['华法琳','莎草']);
  const other={};
  const deploy=controller({force:'bridge',relay:true},other,()=>[buy()]);
  assert.equal(pick(deploy,ps,7,'refresh','buy'),1);
  assert.equal(pick(deploy,ps,8,'end','field'),1);
  assert.equal(feature(other.brick.next,'cardChanged'),0);
});

// A small deterministic stand-in for the simulation worker. Single and
// relay share the first decision and diverge only at the second decision.
function experiment(edit=()=>{}){
  const calls=[];
  const trial=async(seed,play,{seven})=>{
    const {force,relay}=seven.brick;
    const branch=relay?'relay':force??'base';
    calls.push(branch);
    const ps=state(),points={};
    const ctrl=controller(seven.brick,points,r=>r===4?[buy()]:r===6&&ps.board.size?[keep()]:[]);
    const g={seed,bans:['炎'],actual:'复奏',win:true,hiddenCleared:true,rounds:[],court:[],
      modelStats:{modeId:'mode_single_20',version:'0.3.1',placement:'0.2.0',actionFailures:0,placementFallbacks:[]}};
    let layers=0;
    for(let r=1;r<=7;r++){
      const first=r===4;
      const chosen=first?pick(ctrl,ps,r,'refresh','buy'):pick(ctrl,ps,r,'sell','end');
      if(chosen&&first){
        ps.board.set('9,3',unit('鸿雪'));
        layers=210;
      }else if(chosen)layers=520;
      ctrl.layout('after',r,{},ps);
      g.rounds.push({round:r,before:{units:[]},bonds:{萨尔贡:layers}});
      g.court.push({round:r,full:false});
    }
    g.total=layers;
    edit(branch,g,points.brick);
    return {alternative:g,points};
  };
  const run=()=>pairedTrial({seed:100,group:'random'},null,{brick:{parent:{}},seven:{},eight:{}},trial);
  return {calls,run};
}

test('paired trial compares relay with the first changed trajectory, not the original baseline',opts,async()=>{
  const {run,calls}=experiment();
  const row=await run();
  assert.deepEqual(calls,['base','bridge','relay']);
  assert.equal(row.games,3);
  assert.equal(row.events.bridge.r,4);
  assert.equal(row.events.protect,undefined);
  assert.equal(row.follow.bridge.r,6);
  assert.equal(row.follow.bridge.kind,'protect');
  assert.deepEqual([row.out.base.total,row.out.bridge.total,row.out.bridgeRelay.total],[0,210,520]);
  assert.deepEqual(row.out.bridgeRelay.high,['萨尔贡']);
  assert.deepEqual(row.out.bridge.timeline[4].sargon,['鸿雪']);
  assert.equal(row.out.bridgeRelay.timeline[4].sargonLayers,210);
});

test('paired trial rejects drift in the first or second decision and both replay prefixes',opts,async()=>{
  for(const [branch,corrupt] of [
    ['bridge',(g,log)=>{log.moves[0].x[0]++;}],
    ['relay',(g,log)=>{log.moves[0].target='炎';}],
    ['relay',(g,log)=>{log.moves[1].card='异客';}],
    ['bridge',g=>{g.rounds[2].bonds.萨尔贡=1;}],
    ['bridge',g=>{g.court[2].full=true;}],
    ['relay',g=>{g.rounds[4].bonds.萨尔贡=123;}],
    ['relay',g=>{g.court[4].full=true;}],
    ['relay',g=>{g.bans=['聚合'];}]
  ]){
    const {run,calls}=experiment((current,g,log)=>{if(current===branch)corrupt(g,log);});
    await assert.rejects(run(),{code:'ERR_ASSERTION'});
    assert.equal(calls.at(-1),branch);
  }
});
