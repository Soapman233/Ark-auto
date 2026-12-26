import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {validateRanker,checkHoldout} from './bond-ranker.mjs';
import {stackGoal} from '../web/bond-levels.js';

const local=path=>fileURLToPath(new URL('../'+path,import.meta.url));
const python=env=>local('.runtime/'+env+'/'+(process.platform==='win32'?'Scripts/python.exe':'bin/python'));
const sorted=values=>[...values].sort((a,b)=>a-b);

function checkSource(mode,data){
  assert.ok(['bridge','protect','relay'].includes(mode),'未知积木训练手法');
  assert.equal(data.rule,'brick-v1-'+mode,'积木训练手法与样本不匹配');
  assert.deepEqual(data.goal,stackGoal,'积木训练目标不匹配');
  const {features,seeds,rows}=data;
  assert.ok(Array.isArray(features)&&features.length&&features.every(f=>typeof f==='string'&&f.trim())&&
    new Set(features).size===features.length,'积木训练特征无效');
  assert.ok(Array.isArray(seeds)&&seeds.every(Number.isSafeInteger)&&new Set(seeds).size===seeds.length,
    '积木训练来源种子无效');
  assert.ok(Array.isArray(rows)&&rows.length,'缺少积木训练样本');
  // A seed can contribute to each head once. Keep non-triggering openings
  // in sourceSeeds as well so the whole training batch is excluded later.
  const available=new Set(seeds);
  for(const {seed,x,delta} of rows){
    assert.ok(available.delete(seed),'积木样本开局重复或未登记');
    assert.ok(Array.isArray(x)&&x.length===features.length&&x.every(Number.isFinite)&&
      Number.isFinite(delta),'积木训练行无效');
  }
}

export function fit(data){
  assert.ok(data&&typeof data==='object'&&!Array.isArray(data),'积木训练数据无效');
  for(const [mode,dataset] of Object.entries(data))checkSource(mode,dataset);
  const exe=existsSync(python('training-cuda'))?python('training-cuda'):python('placement-env');
  const r=spawnSync(exe,['-B','-X','utf8',local('tools/train_brick.py')],{
    windowsHide:true,encoding:'utf8',maxBuffer:64*1024*1024,input:JSON.stringify({datasets:data})});
  if(r.error)throw r.error;
  if(r.status!==0)throw Error('积木拟合失败 '+r.stderr.slice(-900));
  const result=JSON.parse(r.stdout);
  assert.ok(['cpu','cuda'].includes(result.device));
  assert.deepEqual(Object.keys(result.nets).sort(),Object.keys(data).sort());
  for(const [mode,net] of Object.entries(result.nets)){
    const d=data[mode];
    validateRanker(net,d.features);
    checkHoldout(net,[],d.rule,stackGoal);
    assert.equal(net.training.device,result.device);
    assert.deepEqual(net.training.seeds,sorted(d.rows.map(row=>row.seed)));
    assert.deepEqual(net.training.sourceSeeds,sorted(d.seeds));
  }
  return result;
}
