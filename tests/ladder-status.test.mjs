import test from 'node:test';
import assert from 'node:assert/strict';
import {appendFileSync,linkSync,mkdirSync,mkdtempSync,readFileSync,rmSync,symlinkSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createLadderStatus} from '../lib/ladder-status.mjs';

const encode=(...rows)=>rows.map(r=>JSON.stringify(r)+'\n').join('');
const start=(t,mode='mode_single_16')=>({t,decision:'match start',action:{mode}});
function fixture(t){
  const root=mkdtempSync(join(tmpdir(),'ark-ladder-status-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  function log(adapter,id,...rows){
    const kit=adapter==='strong'?'ark-full':'ark-kit';
    const dir=join(root,'.runtime',kit,'ArkHarness','logs','live',adapter,'game'+String(id).padStart(2,'0'));
    mkdirSync(dir,{recursive:true});
    const path=join(dir,'decisions.jsonl');
    writeFileSync(path,encode(...rows));
    return path;
  }
  return {root,read:createLadderStatus(root),log};
}

test('empty state, real-time append, incomplete write, frozen cache and removal',t=>{
  const {log,read}=fixture(t);
  assert.deepEqual(read(),{latest:null,games:[]});
  const file=log('strong',0,start(100),{t:101,decision:'prep',command:{name:'buy'},
    state:{self:{lp:16},match:{round:4}},inferMs:30});
  const first=read();
  assert.equal(read(),first);
  assert.throws(()=>{first.latest.hp=777;},TypeError);
  assert.deepEqual(first.latest,{model:'Strong',level:16,modeId:'mode_single_16',round:4,hp:16,
    decision:'购买',inferMs:30,at:new Date(101000).toISOString(),prepMs:null,passedRounds:null,outcome:null,prepBudget:95});
  appendFileSync(file,'{malformed}\n'+JSON.stringify({t:102,decision:'starting battle',round:4,
    result:{activePrepMs:12340}}));
  const original=readFileSync(file,'utf8');
  assert.equal(read().latest.prepMs,null);
  assert.equal(readFileSync(file,'utf8'),original);
  appendFileSync(file,'\n');
  assert.equal(read().latest.prepMs,12340);
  appendFileSync(file,encode({t:103,decision:'waiting for battle result',round:4}));
  assert.equal(read().latest.decision,'战斗中');
  rmSync(file);
  assert.deepEqual(read(),{latest:null,games:[]});
});

test('same folder name from two backends, valid settlement only and median per game',t=>{
  const {log,read}=fixture(t);
  log('strong',0,start(20),
    {t:21,decision:'prep',round:14,inferMs:55.8,state:{self:{lp:12}}},
    {t:22,decision:'prep',round:15,inferMs:10.1},
    {t:23,decision:'starting battle',round:15,result:{activePrepMs:31897}},
    {t:24,decision:'boss timing',result:{endLife:9,outcome:'failed'}},
    {t:25,decision:'match end',round:15,result:{passedRounds:14,outcome:'completed'}});
  log('alpha-ark',0,start(10),{t:11,decision:'prep',round:14,inferMs:32},
    {t:12,decision:'match end',round:14,result:{passedRounds:13,outcome:'interrupted'}});
  const {latest,games}=read();
  assert.deepEqual(games.map(x=>[x.model,x.outcome,x.passedRounds,x.inferMs]),
    [['Strong','completed',14,32.95],['AlphaArk','interrupted',13,32]]);
  assert.equal(latest.round,15);
  assert.equal(latest.hp,9);
  assert.equal(latest.prepMs,31897);
  assert.equal(latest.prepBudget,215);
  assert.equal(latest.decision,'已通关');
  assert.deepEqual(Object.keys(games[0]).sort(),
    ['at','inferMs','level','modeId','model','outcome','passedRounds','prepMs','round']);
});

test('multiplayer clocks use the actual mode, not a solo regulation number',t=>{
  const {log,read}=fixture(t);
  for(const [i,mode] of ['funny','normal','hard','abyss'].entries()){
    const modeId='mode_multi_'+mode;
    log('strong',i,{t:i+1,decision:'prep',state:{config:{modeId},match:{round:15}},
      strong:{action:{t:'g.ready'}}});
    const {latest}=read();
    assert.equal(latest.modeId,modeId);
    assert.equal(latest.level,null);
    assert.equal(latest.prepBudget,[null,195,215,215][i]);
    assert.equal(latest.decision,'准备就绪');
  }
  log('alpha-ark',1,start(50,'mode_multi_normal'),
    {t:51,decision:'prep',decisionSource:'clock',alphaArk:{action:{kind:'buy'}},round:8});
  assert.equal(read().latest.decision,'时限保护');
  assert.equal(read().latest.prepBudget,105);
});

test('only controlled fields are projected, and unrelated scenes cannot confirm completion',t=>{
  const {log,read}=fixture(t);
  const secret='PRIVATE-ID-AND-PATH';
  log('alpha-ark',0,start(2,secret));
  log('strong',0,start(1),
    {t:5,decision:'prep',inferMs:-1,command:{name:secret},round:999,state:{self:{lp:secret,playerId:secret}}},
    {t:6,decision:'boss timing',result:{outcome:'completed',passedRounds:14}},
    {t:7,decision:'match end',result:{outcome:secret,passedRounds:14}},
    {t:8,decision:secret,error:secret,inferMs:secret,action:secret,screenshot:secret});
  const data=read();
  assert.equal(data.games.length,1);
  assert.equal(data.latest.decision,'状态待核实');
  for(const key of ['hp','inferMs','prepMs','outcome','passedRounds','round','prepBudget'])
    assert.equal(data.latest[key],null);
  assert(!JSON.stringify(data).includes(secret));
});

test('recent activity first, 12 games at most and no stale results after unlink',t=>{
  const {log,read}=fixture(t);
  const first=log('strong',1,start(1));
  for(let i=2;i<=20;i++)log('strong',i,start(i));
  assert.equal(read().games.length,12);
  assert.deepEqual(read().games.map(x=>Date.parse(x.at)/1000),[20,19,18,17,16,15,14,13,12,11,10,9]);
  appendFileSync(first,encode({t:21,decision:'prep',round:8}));
  assert.equal(read().latest.round,8);
  rmSync(first);
  assert.equal(Date.parse(read().latest.at),20000);
});

test('hard links and linked game folders cannot supply logs',t=>{
  const {root,log,read}=fixture(t);
  const file=log('strong',0,start(40));
  assert.equal(read().games.length,1);
  linkSync(file,join(root,'other.jsonl'));
  assert.equal(read().games.length,0);
  const other=join(root,'hidden');
  mkdirSync(other);
  writeFileSync(join(other,'decisions.jsonl'),encode(start(50)));
  symlinkSync(other,join(file,'..','..','game01'),process.platform==='win32'?'junction':'dir');
  assert.equal(read().games.length,0);
});
