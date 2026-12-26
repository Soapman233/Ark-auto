import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdtempSync,mkdirSync,readFileSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {basename,dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {audit,squadIndex} from '../lib/squad-audit.mjs';
import {features,tag} from '../lib/squad-plan.mjs';
import {stackGoal} from '../web/bond-levels.js';

const root=fileURLToPath(new URL('../',import.meta.url));
const get=f=>JSON.parse(readFileSync(f,'utf8'));
const hash=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const styles=get(join(root,'client/data/styles.json')).filter(s=>['court','leithanien'].includes(s.id));
const files=['lib/desktop-onnx.mjs','lib/squad-pool.mjs','lib/squad-worker.mjs','lib/squad-plan.mjs',
  'lib/native-style-sim.mjs','lib/keepers-layout.mjs','lib/relay-sequence.mjs','lib/preset-policy.mjs',
  'lib/preset-formation.mjs','lib/relay-fit.mjs','client/data/styles.json','tools/squad-run.mjs',
  '.runtime/alpha/training/econ/score7.mjs',...['models/alpha-ark/econ-v0.3.0','models/alpha-ark/scorer.onnx',
    'models/alpha-ark/placement.onnx','harness/adapters/alpha_layout.py'].map(k=>'.runtime/ark-full/ArkHarness/'+k)];
const sources=Object.fromEntries(files.map(k=>[k,hash(join(root,k))]));

function trajectory(style,change,improve){
  const name=style.core[0],uid=2;
  const x=features.map(k=>k==='round'?14:k==='court'?+(style.id==='court'):+(k==='clear'||k===name));
  const first=change?{step:70,r:14,kind:'clear',name,x}:null;
  const changes=change?[
    {step:71,r:14,kind:'clear',uid,out:10,name,to:'bench'},
    {step:72,r:14,kind:'field',uid,name,afterClear:true,to:'field'}
  ]:[];
  const rounds=Array.from({length:15},(_,i)=>{
    const on=change&&i>=13;
    return {r:i+1,uid:on?[uid]:[],members:on?[name]:[],count:+on,active:true,formed:false,
      retained:+(on&&i===14),growth:on&&i===14?8:0,target:i===14?478:470};
  });
  const target=change&&improve?501:500;
  return {opening:{band:style.commander},first,changes,rounds,peakCore:+change,formedRounds:0,
    win:true,both:true,passed:15,decisions:100,target,peak:target,bonds:{[style.main]:target},
    counters:{clear:+change,field:+change,pairs:+change,layout:0,aim:0,protect:0,offer:0,buy:0}};
}

function fixture(t,{phase='valid',bias=.255,improve=true,round=1}={}){
  const home=resolve(tmpdir()),dir=mkdtempSync(join(home,'ark-squad-audit-'));
  t.after(()=>{
    assert.ok(dirname(resolve(dir))===home&&basename(dir).startsWith('ark-squad-audit-'));
    rmSync(dir,{recursive:true});
  });
  mkdirSync(join(dir,'rows'));
  const file=k=>join(dir,k+'.json');
  const save=(k,v)=>writeFileSync(file(k),JSON.stringify(v)+'\n');
  const seeds=[],sourceSeeds=[];
  const plan={id:'squad-'+round,placement:'desktop-onnx',deploy:false,weights:'econ-v0.3.0',
    mode:'mode_single_20',sources,n:4};
  for(const p of ['train',phase])for(const [j,s] of styles.entries())for(let i=0;i<plan.n;i++){
    const seed=2000000000+round*1000000+['train','valid','test'].indexOf(p)*200000+j*90000+i*250;
    const key=p+'-'+s.id+'-'+i;
    const base=trajectory(s,false,false);
    const full=trajectory(s,p!=='train'||i!==0,improve||j===0);
    const out={base,full};
    if(p==='train'){
      sourceSeeds.push(seed);
      if(full.first)seeds.push(seed);
    }else out.learned={...(bias>.25?full:base),first:full.first};
    save('rows/'+key,{key,id:s.id,phase:p,seed,out,stats:{calls:16,layouts:30,restored:+(i===0)}});
  }
  const zeros=features.map(()=>0);
  save('model',{format:'bond-ranker-v1',specialist:tag,threshold:.25,deployed:false,features,
    mean:zeros,scale:zeros.map(()=>1),w1:[zeros],b1:[0],w2:[0],b2:bias,checks:[{x:zeros,score:bias}],
    training:{rule:'relay-sequence-v1',goal:stackGoal,seeds,sourceSeeds,rows:seeds.length}});
  save('train',{...plan,phase:'train',model:null});
  save(phase,{...plan,phase,model:hash(file('model'))});
  function change(k,edit){
    const x=get(file(k));edit(x);save(k,x);
  }
  return {dir,change,rehash:()=>change(phase,p=>p.model=hash(file('model')))};
}

test('批次仅接受 1 至 99 的整数和无前导零的十进制字符串',()=>{
  for(let i=1;i<=99;i++){
    assert.equal(squadIndex(i),i);
    assert.equal(squadIndex(String(i)),i);
  }
  for(const invalid of [0,-1,100,1.5,'0','01','010','100','1e1',' 9','9 ','9\n','９','+9',null,true,[9]])
    assert.throws(()=>squadIndex(invalid),/批次编号/);
});
test('两位批次按完整编号计算种子，拒绝与旧批次末位混用',t=>{
  for(const [round,first] of [[10,2010000000],[11,2011000000],[99,2099000000]]){
    const {dir,change}=fixture(t,{round});
    const result=audit(dir);
    assert.equal(result.onnx.train.restoredSeeds[0],first);
    assert.equal(result.onnx.valid.restoredSeeds[0],first+200000);
    change('rows/valid-court-0',r=>r.seed=2000200000+(round%10)*1000000);
    assert.throws(()=>audit(dir),/种子重复或不在采样区间/);
  }
});
test('归档计划的非法批次不能通过数值转换绕过检查',t=>{
  const {dir,change}=fixture(t);
  for(const p of ['train','valid'])change(p,plan=>plan.id='squad-01');
  assert.throws(()=>audit(dir),/批次编号/);
});
test('只按独立结果验收，单列 ONNX 恢复且从不自动部署',t=>{
  const {dir}=fixture(t,{phase:'test'});
  const r=audit(dir,'test');
  assert.ok(r.pass&&!r.deployed);
  assert.equal(r.examples,6);
  assert.equal(r.onnx.test.restored,2);
  assert.equal(r.onnx.train.restoredSeeds.length,2);
  assert.equal(r.overall.learned.growing,8);
  assert.equal(r.byStyle.court.learned.targetHigh,4);
});
test('整体有收益仍须两种流派分别通过原门槛',t=>{
  const {dir}=fixture(t,{improve:false});
  const r=audit(dir);
  assert.equal(r.overallPass,true);
  assert.equal(r.pass,false);
  assert.deepEqual(r.stylePass,{court:true,leithanien:false});
});
test('严格大于阈值才允许改动，未采纳时也要复现整条基线轨迹',t=>{
  const {dir,change}=fixture(t,{bias:.25});
  assert.equal(audit(dir).overall.learned.changed,0);
  change('rows/valid-court-0',r=>r.out.learned.decisions++);
  assert.throws(()=>audit(dir),/逐项复现/);
  change('rows/valid-court-0',r=>r.out.learned=r.out.full);
  assert.throws(()=>audit(dir),/评分不符/);
});
test('检查权重及来源 SHA 和所有训练开局，含无干预样本',t=>{
  const {dir,change,rehash}=fixture(t);
  change('model',m=>m.training.sourceSeeds.shift());
  assert.throws(()=>audit(dir),/模型 SHA/);
  rehash();
  assert.throws(()=>audit(dir),assert.AssertionError);
  for(const p of ['valid','train'])change(p,m=>m.sources['lib/squad-plan.mjs']='0'.repeat(64));
  assert.throws(()=>audit(dir),/来源 SHA/);
});
test('旧批次的来源优先使用本批的归档，不以新源码覆盖',t=>{
  const {dir,change}=fixture(t);
  mkdirSync(join(dir,'src/lib'),{recursive:true});
  const key='lib/squad-plan.mjs',archive=join(dir,'src',key);
  writeFileSync(archive,'// prior version');
  assert.throws(()=>audit(dir),/来源 SHA/);
  for(const p of ['train','valid'])change(p,m=>m.sources[key]=hash(archive));
  assert.equal(audit(dir).pass,true);
});
test('不能复用训练种子或给同一换人对伪造不同的部署 UID',t=>{
  const {dir,change}=fixture(t);
  const key='rows/valid-court-0';
  change(key,r=>r.seed=2001000000);
  assert.throws(()=>audit(dir),/种子重复/);
  change(key,r=>{r.seed=2001200000;r.out.full.changes[1].uid=34;});
  assert.throws(()=>audit(dir),/UID/);
  change(key,r=>r.out.full.changes[0].uid=34);
  assert.throws(()=>audit(dir),/整备末/);
});
