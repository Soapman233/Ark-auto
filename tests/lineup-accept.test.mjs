import assert from 'node:assert/strict';
import {existsSync,mkdirSync,mkdtempSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {test} from 'node:test';
import {features,styles} from '../lib/lineup-policy.mjs';
import {packageRoot,release,verifyHandoff,verifyPackage} from '../tools/lineup-accept.mjs';

const available=existsSync(join(release,'.runtime/ark-full/ArkHarness/runtime/python.exe'));

test('本地校验跟随启动器选择的版本，显式指定的回放目录优先',t=>{
  const base=mkdtempSync(join(tmpdir(),'ark-launch-'));
  t.after(()=>rmSync(base,{recursive:true,force:true}));
  const legacy=join(base,'dist','ArkAuto-Joint-win-x64');
  const active=join(base,'dist','ArkAuto-Joint134-Alliance13-win-x64');
  mkdirSync(legacy,{recursive:true});
  mkdirSync(active);
  mkdirSync(join(base,'dist','ArkAuto-Joint999-Alliance13-win-x64'));
  const cmd=join(base,'启动卫戍助手.cmd');
  assert.equal(packageRoot(base),legacy);
  writeFileSync(cmd,'@echo off\r\nset "ARK_DESKTOP=dist\\ArkAuto-Joint134-Alliance13-win-x64.exe"\r\n');
  assert.equal(packageRoot(base),active);
  assert.equal(packageRoot(base,legacy),legacy);
  writeFileSync(cmd,'set "ARK_DESKTOP=dist\\..\\unknown.exe"\n');
  assert.equal(packageRoot(base),legacy);
});
const vector=()=>Array(features.length).fill(0);
function fixture(){
  const mean=vector(),scale=vector().fill(1),w=vector(),x=vector();
  mean[0]=2;scale[0]=3;w[0]=0.5;x[0]=5;
  x[x.length-styles.length]=1;
  const net={format:'bond-ranker-v1',features:[...features],mean,scale,
    w1:[w],b1:[0.2],w2:[3],b2:0.125,support:[0],threshold:0};
  const score=0.125+3*Math.tanh(0.7);
  return {format:'lineup-handoff-v1',deploy:false,eligible:false,selected:[],
    model:'econ-v0.3.0',ids:[...styles],nets:{build:net},probes:[{stage:'build',x,score,take:true}]};
}

test('发布文件与工程一致，另记网页模型源文件差异',{skip:!available},()=>{
  const pkg=verifyPackage();
  assert.equal(pkg.rules,13);
  assert.equal(pkg.study,2);
  assert.ok(Object.keys(pkg.sha256).length>=25);
  assert.equal(pkg.sourceParity,pkg.differingSources.length===0);
});

test('被淘汰的阶段也需复算，严格高于阈值且有训练覆盖才介入',{skip:!available},()=>{
  const h=fixture();
  h.nets.hold={...h.nets.build,support:[1]};
  h.nets.stack={...h.nets.build,w2:[0],threshold:0.125};
  h.probes.push({...h.probes[0],stage:'hold',take:false},{...h.probes[0],stage:'stack',score:0.125,take:false});
  const result=verifyHandoff(h);
  assert.equal(result.scoreParity,true);
  assert.ok(result.maxError<1e-8);
  assert.deepEqual(result.counts,{build:1,hold:1,stack:1});
  assert.equal(result.eligible,false);
  h.selected=['build'];h.eligible=true;
  assert.equal(verifyHandoff(h).eligible,true);
});

test('无模型只表示没有探针，不宣称已验证评分',{skip:!available},()=>{
  const h={...fixture(),nets:{},probes:[]};
  assert.equal(verifyHandoff(h).scoreParity,null);
  h.selected=['hold'];
  assert.throws(()=>verifyHandoff(h),/缺少权重/);
});

test('拒绝格式漂移、非法特征、缺失阶段和流派错位',()=>{
  for(const change of [
    h=>h.deploy=true,h=>h.model='econ-v0.3.1',h=>h.ids.reverse(),h=>h.probes=[],
    h=>h.nets.build.scale[0]=0,h=>h.nets.build.features.reverse(),
    h=>h.nets.build.support=[styles.length],h=>h.nets.build.b2=NaN,
    h=>h.probes[0].stage='other',h=>h.probes[0].x[features.length-1]=1,
    h=>h.probes[0].x.pop(),h=>h.nets.build.w1[0]=[0]
  ]){
    const h=fixture();change(h);
    assert.throws(()=>verifyHandoff(h));
  }
});

test('拒绝错误的分数或介入选择，即使该模型未入选',{skip:!available},()=>{
  const h=fixture();
  h.probes[0].take=false;
  assert.throws(()=>verifyHandoff(h),/判定不一致/);
  h.probes[0].take=true;
  h.probes[0].score+=0.001;
  assert.throws(()=>verifyHandoff(h),/评分与探针不一致/);
});
