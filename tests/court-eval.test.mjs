import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdirSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {stackGoal} from '../web/bond-levels.js';

const cli=fileURLToPath(new URL('../tools/court-eval.mjs',import.meta.url));
const load=path=>JSON.parse(readFileSync(path,'utf8'));
const save=(path,value)=>writeFileSync(path,JSON.stringify(value));
function row(bonds,{win=true,hidden=win,full=false}={}) {
  return {rounds:[{bonds}],win,hiddenReached:win,hiddenCleared:hidden,
    total:Object.values(bonds).reduce((a,b)=>a+b,0),court:[{full},{full:false}]};
}
function pair(seed,x,base,alt=base) {
  return {seed,decision:x===null ? null : {x:[x],round:1},changed:x!==null,
    baseline:{...base,seed},alternative:{...alt,seed}};
}

function experiment(t) {
  const root=mkdtempSync(join(tmpdir(),'ark-court-eval-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  const input=join(root,'model.json'), selected=join(root,'selected.json');
  const features=['x'],goal=stackGoal,rule='court-test';
  save(input,{format:'bond-ranker-v1',features,mean:[0],scale:[1],
    w1:[[1]],b1:[0],w2:[1],b2:0,checks:[{x:[0],score:0}],
    training:{goal,rule,seeds:[1],sourceSeeds:[1,2]}});
  function batch(name,pairs) {
    const dir=join(root,name);
    mkdirSync(dir);
    save(join(dir,'config.json'),{rule,features,goal,model:null,seeds:pairs.map(p=>p.seed)});
    for(const p of pairs) save(join(dir,p.seed+'.json'),p);
    return dir;
  }
  function run(...args) {
    const result=spawnSync(process.execPath,[cli,...args],{encoding:'utf8'});
    if(result.status!==0) throw Error(result.stderr);
  }
  return {input,selected,batch,run};
}

test('court CLI freezes a safe cutoff and reports paired wins on every test opening',t=>{
  const {input,selected,batch,run}=experiment(t);
  const valid=batch('valid',[
    pair(101,0.05,row({A:999}),row({A:999},{win:false})),
    pair(102,0.2,row({A:500}),row({A:999})),
    pair(103,1,row({A:100}),row({A:700}))
  ]);
  run('select',input,valid,selected);
  const {selection}=load(selected);
  assert.equal(selection.threshold,0.1);
  assert.deepEqual(selection.candidates.map(c=>c.changes),[3,2,1]);
  assert.throws(()=>run('test',selected,valid),/重叠/);
  const dir=batch('test',[
    pair(201,0.2,row({A:500}),row({甲:999,乙:999,丙:999,丁:999,戊:199,己:500},{full:true})),
    pair(202,1,row({A:600}),row({A:200})),
    pair(203,0.02,row({A:200}),row({A:600})),
    pair(204,null,row({A:999},{win:false,full:true})),
    pair(205,null,row({绝技:999,A:501},{hidden:false}))
  ]);
  assert.throws(()=>run('test',input,dir),/固定阈值/);
  run('test',selected,dir);
  const summary=load(join(dir,'evaluation.json'));
  assert.equal(summary.diagnosticOnly,false);
  assert.equal(summary.decisions,3);
  assert.equal(summary.changes,2);
  assert.equal(summary.baseline.high,2);
  assert.equal(summary.always.high,3);
  assert.deepEqual(summary.byLevel.baseline,{low:0,mid:2,high:2,capped:0,unclassified:0});
  assert.deepEqual(summary.byLevel.learned,{low:0,mid:2,high:2,capped:1,unclassified:0});
  assert.deepEqual(summary.learned,{
    games:5,wins:4,hidden:3,reached:4,high:2,multiHigh:1,capped:1,multiCapped:1,fourCapped:1,
    bestPeak:999,medianPeak:350.5,meanPeak:475,bestSeed:201,full:2,fullCapped:1,
    highGained:1,highLost:1,cappedGained:1,cappedLost:0
  });
  const csv=readFileSync(join(dir,'evaluation.csv'),'utf8').trim().split('\r\n');
  assert.equal(csv.length,6);
  assert.match(csv[1],/"甲、乙、丙、丁",999,1,1,4,4$/);
  assert.match(csv[4],/^204,,,0,/);
  assert.match(csv[5],/"A",501,0,0,1,0$/);
});

test('court CLI labels an ineligible cutoff as diagnostic and handles no main wins',t=>{
  const {input,selected,batch,run}=experiment(t);
  const valid=batch('valid',[pair(101,1,row({A:100}),row({A:999},{hidden:false}))]);
  run('select',input,valid,selected);
  const dir=batch('test',[pair(201,null,row({A:999},{win:false}))]);
  run('test',selected,dir);
  const summary=load(join(dir,'evaluation.json'));
  assert.equal(summary.diagnosticOnly,true);
  assert.equal(summary.threshold,0.25);
  assert.equal(summary.learned.games,1);
  assert.equal(summary.learned.capped,0);
  for(const key of ['medianPeak','meanPeak','bestPeak','bestSeed']) assert.equal(summary.learned[key],null);
  const bands=batch('bands',[pair(301,null,row({A:199})),pair(302,null,row({绝技:0}))]);
  run('test',selected,bands);
  assert.deepEqual(load(join(bands,'evaluation.json')).byLevel.learned,
    {low:1,mid:0,high:0,capped:0,unclassified:1});
});
