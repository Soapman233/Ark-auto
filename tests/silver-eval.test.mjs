import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdirSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {stackGoal} from '../web/bond-levels.js';

const cli=fileURLToPath(new URL('../tools/silver-eval.mjs',import.meta.url));
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const write=(file,obj)=>writeFileSync(file,JSON.stringify(obj));
const rule='silver-conditional-v3-synthetic';

function game(skill,{win=true,hidden=win,other={},behind='凛御银灰',full=true,
  credit=0,round=2,trace=false}={}){
  const bonds=skill===null?other:{灵巧:skill,...other};
  const row={win,hiddenReached:win,hiddenCleared:hidden,rounds:[{bonds:{}},{bonds}],
    total:Object.values(bonds).reduce((a,b)=>a+b,0)};
  if(trace || credit){
    row.court=[{round:1,full:false},{round:2,full,behind}];
    row.gains={[round]:{rear:{灵巧:credit,精准:12},self:{灵巧:8}}};
  }
  return row;
}
const pair=(seed,x,a,b=a)=>({seed,changed:x!==null,decision:x===null?null:{round:2,x:[x]},
  baseline:{seed,...a},alternative:{seed,...b}});

// x maps to tanh(x), so 0.05, 0.2, 0.35 and 1 occupy four distinct bands.
function fixture(t){
  const root=mkdtempSync(join(tmpdir(),'silver-test-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  const model=join(root,'model.json'),chosen=join(root,'selected.json');
  const features=['x'];
  write(model,{format:'bond-ranker-v1',features,mean:[0],scale:[1],w1:[[1]],b1:[0],
    w2:[1],b2:0,checks:[{x:[0],score:0}],
    training:{rule,goal:stackGoal,seeds:[1],sourceSeeds:[1,2]}});
  function batch(name,pairs,override={}){
    const dir=join(root,name);
    mkdirSync(dir);
    write(join(dir,'config.json'),{rule,goal:stackGoal,features,model:null,
      seeds:pairs.map(p=>p.seed),...override});
    for(const p of pairs)write(join(dir,p.seed+'.json'),p);
    return dir;
  }
  function run(...args){
    const result=spawnSync(process.execPath,[cli,...args],{encoding:'utf8'});
    if(result.status!==0)throw Error(result.stderr);
  }
  const select=dir=>{run('select',model,dir,chosen);return read(chosen).selection;};
  const evaluate=dir=>{run('test',chosen,dir);return read(join(dir,'evaluation.json'));};
  return {model,chosen,batch,run,select,evaluate};
}

test('frozen silver selector compares every game and credits the same round and same bond only',t=>{
  const {batch,select,evaluate}=fixture(t);
  const valid=batch('valid',[
    pair(101,0.05,game(700),game(999,{hidden:false})),
    pair(102,0.2,game(501),game(999,{credit:1})),
    pair(103,0.35,game(999),game(701)),
    pair(104,1,game(300),game(800))
  ]);
  const selection=select(valid);
  assert.equal(selection.threshold,0.1);
  assert.equal(selection.diagnosticOnly,false);
  assert.deepEqual(selection.candidates.map(c=>c.changes),[4,3,2,1]);
  const dir=batch('test',[
    pair(201,0.2,game(500),game(999,{credit:6})),
    pair(202,1,game(600),game(999,{credit:5,hidden:false})),
    pair(203,0.35,game(800),game(199,{credit:9,round:1})),
    pair(204,1,game(501),game(200,{trace:true})),
    pair(205,null,game(null,{other:{绝技:0}})),
    pair(206,null,game(999,{win:false,credit:5})),
    pair(207,1,game(0),game(500,{credit:4,other:{精准:999}})),
    pair(208,0.05,game(1),game(999,{credit:7})),
    pair(209,1,game(300),game(501,{credit:10,behind:'霍尔海雅'})),
    pair(210,1,game(500),game(999,{credit:3,full:false})),
    pair(211,1,game(501),game(501,{credit:1}))
  ]);
  const stats=evaluate(dir),s=stats.learned;
  assert.deepEqual([stats.decisions,stats.changes,stats.threshold,stats.diagnosticOnly],[9,8,0.1,false]);
  assert.deepEqual([s.games,s.wins,s.hidden,s.high,s.mid,s.low,s.unclassified],[11,10,9,6,1,2,1]);
  assert.deepEqual([s.highGained,s.highLost,s.highNet],[4,2,2]);
  assert.deepEqual([s.bestSkill,s.bestPeak,s.capped,s.skillHigh],[999,999,4,5]);
  assert.deepEqual([s.silver,s.silverOnly,s.effective,s.effectiveHidden],[7,2,5,3]);
  assert.deepEqual([s.effectiveHiddenHigh,s.effectiveHiddenCapped,s.hiddenHigh],[2,1,5]);
  assert.equal(stats.always.effectiveHiddenCapped,2);
  const csv=readFileSync(join(dir,'evaluation.csv'),'utf8');
  assert.ok(csv.startsWith('\uFEFF'));
  const lines=csv.trimEnd().split('\r\n');
  assert.equal(lines.length,12);
  assert.ok(lines.every(line=>line.split(',').length===lines[0].split(',').length));
  assert.match(lines[1],/,999,1,1,6,0,1,1,1$/);
  assert.match(lines[3],/,199,1,0,0,1,0,0,0$/);
  assert.match(lines[5],/^205,,,0,/);
});

test('loss of any protected count and zero changes prevent promotion',t=>{
  const {batch,select,evaluate}=fixture(t);
  for(const [id,a,b] of [
    ['main',game(10,{hidden:false}),game(10,{win:false})],
    ['hidden',game(199),game(999,{hidden:false})],
    ['high',game(501),game(500,{credit:3})]
  ]){
    const sel=select(batch(id,[pair(101,1,a,b)]));
    assert.equal(sel.threshold,0.5);
    assert.equal(sel.diagnosticOnly,true);
  }
  const sel=select(batch('empty',[pair(101,0,game(10),game(999,{credit:2}))]));
  assert.equal(sel.diagnosticOnly,true);
  assert.ok(sel.candidates.every(c=>c.changes===0));
  const result=evaluate(batch('test',[pair(201,1,game(999,{win:false}),game(999,{credit:1}))]));
  assert.equal(result.diagnosticOnly,true);
  assert.equal(result.changes,1);
  for(const key of ['bestSkill','bestPeak','meanPeak'])assert.equal(result.baseline[key],null);
});

test('tie breaks favour effective high, hidden high, effective hidden and then mean peak',t=>{
  const {select,batch}=fixture(t);
  for(const [id,a,b] of [
    ['confirmed',game(999),game(501,{credit:1})],
    ['hidden',game(500,{credit:2}),game(501)],
    ['effective',game(500),game(200,{credit:4})],
    ['mean',game(200),game(400)]
  ]){
    const sel=select(batch(id,[pair(101,0.2,a,b),pair(102,1,game(200),game(200))]));
    assert.ok(sel.threshold<=0.1,id);
    assert.equal(sel.diagnosticOnly,false);
  }
});

test('validation rejects duplicate or overlapping openings, altered pairs and altered thresholds',t=>{
  const {select,batch,evaluate,model,chosen,run}=fixture(t);
  const a=game(501),b=game(600);
  const valid=batch('valid',[pair(100,1,a,b)]);
  assert.throws(()=>select(batch('train',[pair(2,1,a,b)])),/重叠/);
  assert.throws(()=>select(batch('duplicates',[pair(3,1,a,b),pair(3,1,a,b)])),/重复/);
  assert.throws(()=>select(batch('wrongModel',[pair(4,1,a,b)],{model:{}})),/未经筛选/);
  assert.throws(()=>select(batch('wrongFeatures',[pair(5,1,a,b)],{features:['bad']})),/特征/);
  assert.throws(()=>select(batch('wrongPair',[pair(6,null,a,b)])));
  const bad=pair(7,1,a,game(600));
  bad.alternative.rounds[0].bonds={灵巧:1};
  assert.throws(()=>select(batch('wrongPrefix',[bad])));
  assert.throws(()=>run('test',model,valid),/固定阈值/);
  select(valid);
  assert.throws(()=>evaluate(valid),/重叠/);
  const m=read(chosen);
  m.selection.threshold=0;
  write(chosen,m);
  assert.throws(()=>evaluate(valid),/阈值发生变化/);
  const other=read(model);
  other.training.rule='court-999-rush-v2-synthetic';
  write(model,other);
  assert.throws(()=>select(batch('oldRule',[pair(8,1,a,b)],{rule:other.training.rule})),/独立的银灰/);
});
