// Recompute paired evaluation from the individual simulated trajectories,
// then ship only statistics, a disabled model and its holdout score checks.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,readdirSync,mkdirSync,existsSync,renameSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {compareRelay} from '../lib/relay-fit.mjs';
import {features,threshold} from '../lib/relay-sequence.mjs';
import {validateRanker,rankScore} from '../lib/bond-ranker.mjs';
import {checkStyles} from '../lib/keepers-fit.mjs';
import {styles,specialist} from '../lib/keepers.mjs';

const root=fileURLToPath(new URL('../',import.meta.url)),lab=join(root,'runs/desktop-lab');
const read=f=>JSON.parse(readFileSync(f,'utf8'));
const hash=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const data=join(root,'client/data'),catalog=read(join(data,'styles.json'));
const label=id=>catalog.find(s=>s.id===id).name;
const count=(a,f)=>a.filter(f).length;
function rows(dir,phase){
  const folder=join(dir,'rows');
  return readdirSync(folder).filter(k=>k.startsWith(phase+'-')&&k.endsWith('.json'))
    .map(k=>read(join(folder,k))).sort((a,b)=>a.seed-b.seed);
}
function save(f,v){
  const tmp=f+'.tmp';
  writeFileSync(tmp,typeof v==='string'?v:JSON.stringify(v)+'\n');
  renameSync(tmp,f);
}
function snapshot(batch,samples,v,pass){
  const {n,changed,both,formedBoth,max}=v;
  return {batch,samples,n,changed,both,formedBoth,max,pass};
}

export function verifyBatch(batch,seen=new Set()){
  const dir=join(lab,batch);
  const plan=read(join(dir,'plan.json')),summary=read(join(dir,'summary.json'));
  assert.equal(read(join(dir,'status.json')).phase,'done');
  assert.ok(!plan.deploy&&!summary.deployed&&plan.objective===specialist&&plan.mode==='mode_single_20');
  for(const [key,want] of Object.entries(plan.sources)){
    const stored=join(dir,'src',key);
    assert.equal(hash(existsSync(stored)?stored:join(root,key)),want,key);
  }
  const train=rows(dir,'train'),valid=rows(dir,'valid');
  const model=validateRanker(read(join(dir,'model.json')),features);
  assert.ok(model.specialist===specialist&&model.threshold===threshold&&model.deployed===false);
  assert.deepEqual(model.supportedStyles,styles);
  assert.equal(model.guarded??false,plan.guarded??false);
  assert.equal(model.once??false,plan.once??false);
  assert.deepEqual(model.training.sourceSeeds,train.map(r=>r.seed));
  assert.deepEqual(model.training.seeds,train.filter(r=>r.out.full.first).map(r=>r.seed));
  for(const [phase,entries] of [['train',train],['valid',valid]]){
    for(const id of styles)assert.equal(count(entries,r=>r.id===id),plan[phase][id]);
    for(const r of entries){
      assert.ok(!seen.has(r.seed)&&r.phase===phase&&styles.includes(r.id));
      seen.add(r.seed);
      const {base,full,learned}=r.out;
      assert.deepEqual(base.opening,full.opening);
      assert.equal(!!learned,phase==='valid');
      if(learned){
        assert.deepEqual(learned.first,full.first);
        const ref=learned.changes.length?full:base;
        for(const k of ['opening','rounds','changes','bonds','win','both','target','decisions','drops','counters'])
          assert.deepEqual(learned[k],ref[k],k);
      }
      for(const v of Object.values(r.out)){
        if(plan.once)assert.ok(v.counters.protect<=1);
        if(plan.guarded)assert.ok(v.changes.length<=5&&v.counters.clear<=1);
        for(const [i,c] of v.changes.entries()){
          if(c.kind!=='clear')continue;
          const a=v.changes[i+1];
          assert.ok(a.afterClear&&a.r===c.r&&a.uid===c.uid&&a.step===c.step+1);
        }
      }
    }
  }
  const result=compareRelay(valid,model);
  checkStyles(result,train,valid,model);
  assert.deepEqual(summary,{...result,games:2*train.length+3*valid.length,train:train.length,
    examples:model.training.rows,valid:valid.length});
  const checks=valid.filter(r=>r.out.full.first).map(r=>{
    const x=r.out.full.first.x,score=rankScore(model,x),take=score>threshold;
    assert.equal(take,!!r.out.learned.changes.length);
    return {style:r.id,x,score,take};
  });
  for(const id of styles)assert.ok(checks.some(t=>t.style===id));
  return {batch,model,checks,summary};
}

export function coverage(latest){
  const dir=join(lab,'lineup-1'),lineup=read(join(dir,'results.json'));
  const seeds=['build','hold','stack'].map(k=>new Set(read(join(dir,'model-'+k+'.json')).training.seeds));
  const train=rows(dir,'train');
  const out={schema:1,styles:{}};
  for(const {id,combo} of lineup.byStyle){
    const samples=seeds.reduce((n,set)=>n+count(train,r=>r.id===id&&set.has(r.seed)),0);
    out.styles[id]=snapshot('lineup-1',samples,combo.next,lineup.eligible&&combo.pass);
  }
  const {batch,summary}=latest;
  for(const id of styles){
    const audit=summary.audit[id];
    out.styles[id]=snapshot(batch,audit.samples,summary.byStyle[id].learned,audit.pass);
  }
  assert.deepEqual(Object.keys(out.styles).sort(),catalog.filter(s=>s.status==='rules').map(s=>s.id).sort());
  return out;
}

export function replay(folder,modelFile,checks){
  const kit=join(folder,'.runtime/ark-full/ArkHarness/runtime/python.exe');
  const proc=spawnSync(kit,['-I','-B','-X','utf8',join(folder,'tools/desktop_specialist.py'),modelFile],
    {input:JSON.stringify(checks),encoding:'utf8',windowsHide:true,timeout:20000});
  if(proc.error)throw proc.error;
  assert.equal(proc.status,0,proc.stderr);
  const actual=JSON.parse(proc.stdout);
  assert.equal(actual.length,checks.length);
  let maxError=0;
  for(const [i,row] of actual.entries()){
    assert.equal(row.take,checks[i].take);
    maxError=Math.max(maxError,Math.abs(row.score-checks[i].score));
  }
  assert.ok(maxError<1e-8);
  return {checked:checks.length,maxError};
}

function main(){
  const seen=new Set();
  const batches=[1,2,3].map(i=>verifyBatch('keepers-'+i,seen));
  const latest=batches.at(-1),dir=join(lab,latest.batch);
  const {checked,maxError}=replay(root,join(dir,'model.json'),latest.checks);
  const out=coverage(latest);
  const report=['# 单人 N20 核心保留与换人验收','',
    '三批使用 '+seen.size+' 个互不重复的开局。每批每个流派单独取 96 个训练开局和 48 个独立验收开局。仅选核心入池、主盟约可用的开局，未覆盖所有禁用组合。每一行从相同开局比较桌面同价购卡基线与模型筛选后的候选策略。各批开局不同，不直接比较批次胜率。','',
    '第一批优先保留和主动购入核心。第二批不再为保护额外购卡或升本，每局最多改动五个经济动作。第三批每局最多保护一次，要求主盟约已激活且存在关键组合。腾位后重新查询合法动作，确认同一干员在同一回合立即上场。','',
    '|批次|流派|训练样本|介入局|主线|双通|终局成型且双通|原双通丢失 / 新增|主盟约最高层|筛选|',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|---|'];
  for(const {batch,summary} of batches)for(const id of styles){
    const {base,learned:v}=summary.byStyle[id],a=summary.audit[id];
    const compare=k=>base[k]+' → '+v[k];
    report.push('|'+['['+batch+'](../'+batch+'/summary.json)',label(id),a.samples,v.changed,
      ...['win','both','formedBoth'].map(compare),v.bothLoss+' / '+a.learned.gainedSeeds.length,
      compare('max'),a.pass?'通过':'未通过'].join('|')+'|');
  }
  report.push('','双通指主线与隐藏战均通过。成型依据终局整备末的盟约、核心和站位判断。主盟约最高层统计所有开局，未激活按零层计。','',
    '## 最新批次的换人结果','');
  for(const id of styles){
    const a=latest.summary.audit[id],v=latest.summary.byStyle[id].learned;
    report.push('- '+label(id)+'共腾位 '+a.learned.fullSwaps+' 次，留至下一回合整备末 '+a.learned.carriedPairs+
      ' 次。卖掉最后一张同名核心的次数从 '+a.base.lastSold+' 变为 '+a.learned.lastSold+
      '。目标盟约超过 500 层且双通 '+v.targetHigh+' 局。');
  }
  report.push('','## 客户端复核','',
    '客户端附带最新候选用于离线复核。内置 Python 与训练端对 '+checked+' 个有不同建议的验收开局评分一致，最大绝对误差为 '+maxError+'。未替换实机 AlphaArk 0.3.0。模拟使用引擎布阵，实机使用 ONNX。本报告不代表实机胜率。','');
  mkdirSync(join(data,'lab'),{recursive:true});
  save(join(data,'lab/model.json'),latest.model);
  save(join(data,'lab/checks.json'),latest.checks);
  save(join(data,'coverage.json'),out);
  save(join(dir,'report.md'),report.join('\n'));
  console.log({openings:seen.size,checked,maxError,styles:Object.keys(out.styles).length});
}
if(process.argv[1]===fileURLToPath(import.meta.url))main();
