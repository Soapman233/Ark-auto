import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync,existsSync} from 'node:fs';
import {join} from 'node:path';
import {actionCost,actionReserve,windowFor,selectExit,cleanBoard,executePlan} from '../lib/joint-economy.mjs';
import {runDir,verifyRow} from '../tools/squad-economy.mjs';
import {fixture,report} from '../tools/squad-economy-report.mjs';

const read=f=>JSON.parse(readFileSync(f,'utf8'));
function state(){
  const board=new Map([['3,2',{kind:'chess',id:'a',dir:'LEFT',uid:11}]]);
  return {board,hand:Array(10).fill(null),temp:[],bandId:'band_bonus',deployCap:1,deployCount:1,
    shop:{slots:[{kind:'chess',id:'a'}]},deployMap:()=>new Map([['3,2',true]]),
    completesChessMerge:id=>['a','b','c'].includes(id),
    gd:{baseIdOf:id=>id,chess:id=>({name:id})},
    find:uid=>({piece:[...board.values()].find(p=>p.uid===uid)})};
}

test('layout entry, exact boundary, one more purchase, direct ready',()=>{
  const w=windowFor(8,false,12.1);
  assert.deepEqual(w,{floor:12,steps:2,end:25.9,next:38,direct:24.1});
  assert.equal(selectExit(24.1,w,true,true),'ready');
  assert.equal(selectExit(25.9,w,true,true),null);
  assert.equal(selectExit(25.901,w,true,true),'early');
  assert.equal(selectExit(38,w,true,true),'early');
  assert.equal(selectExit(38.001,w,true,true),null);
  assert.equal(selectExit(38,w,false,true),null);
  assert.equal(selectExit(38,w,true,false),null);
  assert.equal(selectExit(NaN,w,true,true),'ready');
  const boss=windowFor(8,true,27);
  assert.deepEqual(boss,{floor:26,steps:8,end:58.5,next:85.5,direct:53});
  assert.equal(selectExit(58.51,boss,true,true),'early');
  assert.equal(selectExit(53,boss,true,true),'ready');
});

test('a sale or equipment may need more time than the single gesture',()=>{
  const ps=state();
  const sell={kind:'sell',uid:11},equip={kind:'equip',item:11};
  const p=ps.board.get('3,2');
  p.id='chess_char_3_17_a';
  assert.equal(actionCost(ps,sell),6.2);
  assert.equal(actionReserve(ps,sell),27);
  assert.equal(selectExit(19.577,windowFor(8,false,actionReserve(ps,sell)),true,true),'ready');
  for(const [id,budget] of [['chess_item_4_01_e_a',55],['chess_item_5_03_e_a',30],
    ['chess_item_4_15_e_b',55],['chess_item_5_04_e_b',5.8]]){
    p.id=id;
    assert.equal(actionCost(ps,equip),5.8);
    assert.equal(actionReserve(ps,equip),budget);
  }
});

test('merge credit and additional reward chains use different amounts',()=>{
  const ps=state(),buy={kind:'buy',idx:0};
  const unit=id=>({kind:'chess',id});
  assert.equal(actionReserve(ps,buy),27);
  ps.hand[0]=unit('b');
  assert.equal(actionReserve(ps,buy),38.8);
  ps.bandId='band_amiya';ps.hand[1]=unit('b');
  assert.equal(actionReserve(ps,buy),27);
  ps.hand[2]=unit('c');
  assert.equal(actionReserve(ps,buy),38.8);
  assert.equal(actionCost(ps,buy),27);
});

test('exclude incomplete boards, core sales, pending rewards and full hands from early layout',()=>{
  const ps=state(),act={kind:'sell',uid:11},style={core:[]};
  assert.ok(cleanBoard(ps,act,style));
  assert.equal(cleanBoard(ps,act,{core:['a']}),false);
  for(const change of [{hand:Array(10).fill({kind:'chess'})},{temp:[{}]},{offers:[{}]},
    {deployCount:0},{tempBlocksReady:true},{hand:[null]}]){
    assert.equal(cleanBoard({...ps,...change},act,style),false);
  }
  assert.equal(cleanBoard(ps,{kind:'equip'},style),false);
  ps.board.get('3,2').dir=null;
  assert.equal(cleanBoard(ps,act,style),false);
});

test('a gesture without an updated board cannot count as a completed step',()=>{
  const ps=state(),piece=ps.board.get('3,2');
  const answer={plan:[[11,'2,2','LEFT']],steps:[{uid:11,source:[3,2],target:[2,2],direction:'LEFT'}],
    info:{selectedSteps:1}};
  ps.find=()=>({piece,key:'3,2'});
  ps.move=()=>({ok:true});
  assert.throws(()=>executePlan(ps,answer,()=>null));
});

test('frozen timed decisions match exported model checks',()=>{
  const data=read(fixture);
  assert.equal(data.live,false);
  assert.equal(data.pairs,120);
  assert.equal(data.groups.length,2);
  assert.ok(data.groups.every(g=>g.pairs===60&&g.rounds>0&&g.expired<=g.shortfalls));
  assert.equal(data.cases.length,new Set(data.cases.map(c=>c.seed)).size);
  assert.ok(data.cases.every(c=>c.take===(c.score>.25)));
  if(!existsSync(join(runDir,'report.json')))return;
  const {bundle,details}=report();
  assert.deepEqual(data,bundle);
  assert.deepEqual(read(join(runDir,'report.json')),details);
  const row=read(join(runDir,'replay/court/286314001.json'));
  const ref={seed:row.seed,opening:row.games.standard.opening};
  assert.equal(verifyRow(row,ref),row);
  row.games.planned.logs[1].left+=1;
  assert.throws(()=>verifyRow(row,ref));
});
