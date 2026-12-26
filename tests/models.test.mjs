import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Worker } from 'node:worker_threads';
import { request } from 'node:http';
import { existsSync } from 'node:fs';
import { installedModels, startPlacement } from '../lib/models.mjs';
import { version, validate } from '../lib/study.mjs';

const controls={seed:1701,level:20,choices:['alpha_econ','alpha_full'],count:1,
  target:'total',goal:300,check:0};

test('the additional decision policies require N20 or experimental N15',()=>{
  for(const id of ['pairs','alpha_econ','alpha_full']){
    for(let level=1;level<=20;level++){
      const input={...controls,level,choices:[id]};
      if(level===15 || level===20) assert.deepEqual(validate(input,[]),input);
      else assert.throws(()=>validate(input,[]),/规程 20/);
    }
  }
});

const integration={
  skip:!installedModels().includes('alpha_full') || !existsSync(new URL('../.runtime/engine/tools/versions/runtime.mjs',import.meta.url)),
  timeout:150000,
};

test('placement reuses a worker socket across framed replies, including bad requests',integration,async t=>{
  const service=startPlacement();
  t.after(()=>service.close());
  const port=await service.ready;
  const sockets=new Set();
  // Exercise the same default agent as the AlphaArk helper thread.
  for(let i=0;i<48;i++){
    const post=i%2===0;
    const res=await new Promise((resolve,reject)=>{
      const req=request({host:'127.0.0.1',port,method:post?'POST':'GET',
        headers:post?{'Content-Type':'application/json','Content-Length':2}:{}},resolve);
      req.on('socket',socket=>sockets.add(socket));
      req.on('error',reject);
      req.end(post?'{}':undefined);
    });
    const chunks=[];
    for await(const buf of res)chunks.push(buf);
    const bytes=Buffer.concat(chunks);
    assert.equal(res.statusCode,post?400:200);
    assert.equal(res.httpVersion,'1.1');
    assert.equal(Number(res.headers['content-length']),bytes.length);
    const data=JSON.parse(bytes);
    if(post)assert.match(data.error,/no state/);
    else assert.equal(data.requests,0);
  }
  assert.equal(sockets.size,1);
});

async function modelRun(t,config){
  const service=startPlacement();
  t.after(()=>service.close());
  const placementPort=await service.ready;
  const worker=new Worker(new URL('../lib/worker.mjs',import.meta.url),
    {workerData:{config,version,placementPort}});
  t.after(()=>worker.terminate());
  const rows=[];
  await new Promise((resolve,reject)=>{
    worker.on('message',m=>{
      if(m.row) rows.push(m.row);
      if(m.done) resolve();
    });
    worker.on('error',reject);
    worker.on('exit',code=>reject(Error('unexpected worker exit '+code)));
  });
  assert.deepEqual(rows.map(r=>r.id),config.choices);
  for(const row of rows) assert.equal(row.modelStats.modeId,'mode_single_'+config.level);
  return rows;
}

test('one paired model run includes real placement responses and respects the activation total',integration,async t=>{
  const rows=await modelRun(t,controls);
  const [econ,full]=rows;
  assert.equal(econ.modelStats.placementRequests,0);
  assert.equal(full.modelStats.placementRequests,full.rounds.length);
  assert.equal(full.modelStats.placementFallbacks.length,0);
  for(const r of rows){
    assert.equal(r.actual,'复奏');
    assert.equal(r.modelStats.actionFailures,0);
    assert.ok(r.modelStats.decisions>0);
    assert.equal(r.total,Object.values(r.rounds.at(-1).bonds).reduce((a,b)=>a+b,0));
  }
  assert.equal(full.hiddenCleared,true);
  assert.equal(full.win,true);
});

test('the experimental N15 worker settles with its own rules and placement model',integration,async t=>{
  const [row]=await modelRun(t,{...controls,seed:16601,level:15,choices:['alpha_full']});
  assert.equal(row.actual,'复奏');
  assert.ok(row.modelStats.decisions>0);
  assert.equal(row.modelStats.placementRequests,row.rounds.length);
  assert.deepEqual(row.modelStats.placementFallbacks,[]);
  assert.equal(row.modelStats.actionFailures,0);
});
