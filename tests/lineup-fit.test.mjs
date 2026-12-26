import assert from 'node:assert/strict';
import {test} from 'node:test';
import {existsSync,readFileSync,readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {compare,examples,evaluate,stats,utility} from '../lib/lineup-fit.mjs';
import {features,styles,stages,wants} from '../lib/lineup-policy.mjs';
import {validateRanker} from '../lib/bond-ranker.mjs';

function result(target,both=true,formed=true){
  return {win:true,both,target,peak:Math.max(target,510),passed:15,acted:[],events:{},
    rounds:[{formed:true,count:2,double:false},{formed,count:2,double:false}],formedRounds:1+Number(formed)};
}
test('终局阵容、指定盟约和 999 需要分别核对，失去双通的收益低于任意双通',()=>{
  const s=stats([result(199),result(200),result(500),result(501),result(999,true,false),result(999,false),result(999)]);
  assert.equal(s.low,1);
  assert.equal(s.high,6);
  assert.equal(s.targetHigh,3);
  assert.equal(s.fullHigh,2);
  assert.equal(s.cap,1);
  assert.equal(s.lost,1);
  for(const k of stages)assert.ok(utility(result(999,false),k)<utility(result(0,true,false),k));
});
test('即使总成绩上升，已有双通或高层丢失仍会阻止晋级',()=>{
  const rows=[result(501),result(0,false),result(0,false)].map((base,i)=>({
    out:{base,candidate:{...result(999,i!==0),acted:['build']}}}));
  const check=()=>compare(rows,r=>r.out.candidate,'build');
  assert.equal(check().improved,true);
  assert.equal(check().bothLoss,1);
  assert.equal(check().pass,false);
  rows[0].out.candidate={...result(500),acted:['build']};
  assert.equal(check().highLoss,1);
  assert.equal(check().pass,false);
  rows[0].out.candidate={...result(999),acted:['build']};
  assert.equal(check().pass,true);
});
test('拒绝重复开局、独立验收开局和干预前不一致的特征',()=>{
  const e={x:Array(features.length).fill(0)};
  const base={...result(10),events:{hold:e}};
  const row={phase:'train',seed:7,out:{base,hold:{...base,acted:['hold']}}};
  assert.equal(examples([row],'hold').rows.length,1);
  assert.throws(()=>examples([row,row],'hold'));
  assert.throws(()=>examples([{...row,phase:'test'}],'hold'));
  row.out.hold.events={hold:{...e,step:1}};
  assert.throws(()=>examples([row],'hold'));
});

const root=new URL('../',import.meta.url),folder=new URL('runs/desktop-lab/lineup-1/',root);
const load=p=>JSON.parse(readFileSync(new URL(p,folder),'utf8'));
const done=existsSync(new URL('status.json',folder))&&load('status.json').phase==='done';
test('存档复算全部对照，核实独立开局、动作兼容性和客户端离线结果',{skip:!done},()=>{
  const plan=load('plan.json');
  for(const [path,digest] of Object.entries({...plan.source,...load('trainer.json')})){
    assert.equal(createHash('sha256').update(readFileSync(new URL(path,root))).digest('hex'),digest);
  }
  const rows=readdirSync(new URL('rows/',folder)).filter(f=>f.endsWith('.json')).map(f=>load('rows/'+f))
    .sort((a,b)=>a.seed-b.seed);
  assert.equal(new Set(rows.map(r=>r.seed)).size,rows.length);
  for(const r of rows){
    const phase=['train','dev','test'].indexOf(r.phase),index=styles.indexOf(r.id);
    assert.ok(phase>=0&&index>=0&&r.slot>=0&&r.slot<plan[r.phase]);
    assert.equal(r.seed,1880000000+phase*300000+index*20000+r.slot*250+r.skipped);
    for(const v of Object.values(r.out)){
      assert.deepEqual(r.out.base.opening,v.opening);
      assert.ok(Object.values(v.events).every(e=>!['link','skipOffer'].includes(e.to)));
      assert.equal(new Set(v.acted).size,v.acted.length);
      const moves=v.changes.filter(c=>c.stage!=='desktop');
      assert.equal(new Set(moves.map(x=>x.r)).size,moves.length);
    }
  }
  const group=k=>rows.filter(r=>r.phase===k);
  for(const name of ['train','dev','test'])assert.equal(group(name).length,styles.length*plan[name]);
  const combo={},accepted={};
  for(const k of stages){
    const stage=load('stage-'+k+'.json'),sample=examples(group('train'),k);
    assert.equal(stage.examples,sample.rows.length);
    if(!stage.examples)continue;
    const net=combo[k]=validateRanker(load('model-'+k+'.json'),features);
    assert.deepEqual(net.training.seeds,sample.rows.map(r=>r.seed));
    assert.deepEqual(net.training.sourceSeeds,sample.seeds);
    const dev=compare(group('dev'),r=>r.out[k]&&wants(net,r.out.base.events[k])?r.out[k]:r.out.base,k);
    assert.deepEqual(dev.next,stage.next);
    assert.equal(stage.pass,dev.pass&&stage.enough);
    if(stage.pass)accepted[k]=net;
  }
  const {summary,handoff}=evaluate(group('test'),{combo,accepted});
  const saved=load('results.json');
  assert.deepEqual(saved,{...summary,games:rows.reduce((n,r)=>n+Object.keys(r.out).length,0),completed:rows.length});
  assert.deepEqual(load('handoff.json'),handoff);
  const client=load('client.json');
  assert.equal(client.ok,true);
  assert.equal(client.deployed,false);
  assert.equal(client.checks.shadow.probes,handoff.probes.length);
});
