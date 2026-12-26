import {spawnSync} from 'node:child_process';
import {readFileSync,readdirSync,writeFileSync,existsSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {features,tag} from '../lib/squad-plan.mjs';
import {validateRanker,rankScore} from '../lib/bond-ranker.mjs';
import {threshold} from '../lib/relay-sequence.mjs';
import {metrics} from '../lib/relay-fit.mjs';

export function reward(a,b){
  const u=metrics(a),v=metrics(b);
  if(u.win>v.win||u.both>v.both||u.formedBoth>v.formedBoth||
     u.high>v.high||u.targetHigh>v.targetHigh||u.cap>v.cap)return -8;
  if(!b.both)return b.win&&!a.win?1:0;
  const extra=3*(v.both-u.both)+4*(v.formedBoth-u.formedBoth)+4*(v.targetHigh-u.targetHigh)+2*(v.cap-u.cap);
  const layers=Math.max(-1.5,Math.min(1.5,(b.target-a.target)/30));
  return extra+layers+2*v.growing+.4*v.carried+.15*(v.keptTwo-u.keptTwo)-.015*v.actions+
    .5*Number(b.target>a.target&&v.both);
}

export function fit(dir){
  const root=fileURLToPath(new URL('../',import.meta.url));
  const read=f=>JSON.parse(readFileSync(join(dir,f+'.json'),'utf8'));
  const sha=f=>createHash('sha256').update(readFileSync(join(root,f))).digest('hex');
  const plan=read('train');
  assert.ok(plan.phase==='train'&&plan.placement==='desktop-onnx'&&!plan.deploy);
  for(const [k,v] of Object.entries(plan.sources))assert.equal(sha(k),v,k);
  const file=join(dir,'model.json');
  assert.ok(!existsSync(file),'不覆盖已冻结的模型');
  const train=readdirSync(join(dir,'rows')).filter(k=>/^train-.*\.json$/.test(k)).map(f=>
    read('rows/'+f.slice(0,-5))).sort((a,b)=>a.seed-b.seed);
  const seeds=train.map(r=>r.seed),rows=[],styleCounts={};
  assert.equal(train.length,2*plan.n);
  assert.equal(new Set(seeds).size,seeds.length);
  for(const {id,phase,seed,out:{base,full}} of train){
    assert.equal(phase,'train');
    assert.deepEqual(base.opening,full.opening);
    if(!full.first)continue;
    styleCounts[id]=(styleCounts[id]??0)+1;
    rows.push({seed,x:full.first.x,delta:reward(base,full)});
  }
  assert.ok(styleCounts.court>=12&&styleCounts.leithanien>=12);
  const ret=spawnSync(join(root,'.runtime/training-cuda/Scripts/python.exe'),
    ['-B','-X','utf8',join(root,'tools/train_relay.py')],{
      input:JSON.stringify({features,rule:'relay-sequence-v1',rows,seeds}),encoding:'utf8',
      timeout:120000,windowsHide:true,maxBuffer:4194304});
  if(ret.error)throw ret.error;
  assert.equal(ret.status,0,ret.stderr.slice(-1000));
  const net=validateRanker(JSON.parse(ret.stdout),features);
  assert.equal(net.training.device,'cuda');
  assert.deepEqual(net.training.seeds,rows.map(r=>r.seed));
  assert.deepEqual(net.training.sourceSeeds,seeds);
  const model={...net,specialist:tag,supportedStyles:['court','leithanien'],threshold,deployed:false,
    plan:plan.id,styleCounts,digests:Object.fromEntries(['tools/squad-fit.mjs','tools/train_relay.py','tools/train_silver_six.py',
      'tools/train_lineup.py','lib/bond-ranker.mjs'].map(k=>[k,sha(k)]))};
  writeFileSync(file,JSON.stringify(model)+'\n',{flag:'wx'});
  const accepts=rows.filter(r=>rankScore(net,r.x)>threshold);
  console.log({styleCounts,accepts:accepts.length,losses:accepts.filter(r=>r.delta===-8).length});
  return model;
}
if(process.argv[1]===fileURLToPath(import.meta.url)){
  assert.match(process.argv[2],/^[1-9][0-9]?$/);
  fit(fileURLToPath(new URL('../runs/desktop-lab/squad-'+process.argv[2]+'/',import.meta.url)));
}
