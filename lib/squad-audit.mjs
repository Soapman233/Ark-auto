// Independent reconstruction from disk. Neither status.json nor aggregate
// scores from a sampler are evidence of a passing held-out evaluation.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {existsSync,readFileSync,readdirSync} from 'node:fs';
import {basename,isAbsolute,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {features,tag} from './squad-plan.mjs';
import {threshold} from './relay-sequence.mjs';
import {rankScore,validateRanker} from './bond-ranker.mjs';
import {compareRelay} from './relay-fit.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const sha=file=>createHash('sha256').update(readFileSync(file)).digest('hex');
const ids=['court','leithanien'];
const styles=read(join(root,'client/data/styles.json')).filter(s=>ids.includes(s.id));
const mandatory=['lib/desktop-onnx.mjs','lib/squad-pool.mjs','lib/squad-worker.mjs','lib/squad-plan.mjs',
  'lib/native-style-sim.mjs','lib/keepers-layout.mjs','lib/relay-sequence.mjs','lib/preset-policy.mjs',
  'lib/preset-formation.mjs','lib/relay-fit.mjs','client/data/styles.json','tools/squad-run.mjs',
  '.runtime/alpha/training/econ/score7.mjs',...['models/alpha-ark/econ-v0.3.0','models/alpha-ark/scorer.onnx',
    'models/alpha-ark/placement.onnx','harness/adapters/alpha_layout.py'].map(k=>'.runtime/ark-full/ArkHarness/'+k)];
const nonnegative=v=>Number.isSafeInteger(v)&&v>=0;
const sorted=xs=>[...xs].sort((a,b)=>a-b);

// Validate the exact input before coercion so "01" never aliases batch 1.
export function squadIndex(value){
  const raw=Number.isSafeInteger(value)?String(value):value;
  assert.match(raw,/^[1-9][0-9]?$/,'批次编号须为 1 至 99 的整数，不能带前导零');
  return Number(raw);
}

function verifySources(dir,sources,required){
  for(const key of required)assert.ok(Object.hasOwn(sources,key),'缺少来源 '+key);
  for(const [file,expected] of Object.entries(sources)){
    assert.ok(!isAbsolute(file)&&!file.split(/[\\/]/).includes('..')&&!file.includes(':'),'异常来源路径');
    const backup=join(dir,'src',file);
    assert.equal(sha(existsSync(backup)?backup:join(root,file)),expected,'来源 SHA 不符 '+file);
  }
}

function checkMoves(x,s){
  const totals={clear:0,field:0,protect:0,offer:0,buy:0,aim:0};
  if('swap' in x.counters)totals.swap=0;
  for(const [i,c] of x.changes.entries()){
    assert.ok(Object.hasOwn(totals,c.kind)&&Number.isSafeInteger(c.step)&&c.step>(x.changes[i-1]?.step??0));
    assert.ok(x.rounds.some(r=>r.r===c.r)&&c.r>=(x.changes[i-1]?.r??1));
    assert.ok(!['link','skipOffer'].includes(c.to));
    totals[c.kind]++;
    if(c.kind==='clear'){
      const next=x.changes[i+1];
      assert.ok(c.to==='bench'&&nonnegative(c.uid)&&nonnegative(c.out)&&c.uid!==c.out,'换位对象无效');
      assert.ok(next?.kind==='field'&&next.afterClear===true&&next.to==='field'&&
        next.step===c.step+1&&next.r===c.r&&next.uid===c.uid&&next.name===c.name,'腾位后未立即部署原定 UID');
      const endpoint=x.rounds[c.r-1];
      // Round snapshots only list the selected style's core operators.
      const core=s.core.includes(c.name);
      assert.ok(!endpoint.uid.includes(c.out)&&endpoint.uid.includes(c.uid)===core&&
        (!core||endpoint.members.includes(c.name)),'换位 UID 与整备末不符');
    }
    if(c.kind==='field'||c.afterClear)assert.ok(c.kind==='field'&&x.changes[i-1]?.kind==='clear','孤立部署');
    if(c.kind==='aim')assert.ok(c.to==='rotate'&&nonnegative(c.uid));
    if(c.kind==='swap')assert.ok(c.to==='swap'&&c.free===-1&&!c.afterClear&&
      nonnegative(c.uid)&&nonnegative(c.out)&&c.out!==c.uid);
    if(c.kind==='offer'||c.kind==='buy')assert.equal(c.to,c.kind);
  }
  for(const [k,n] of Object.entries(totals))assert.equal(x.counters[k],n,'动作计数不符 '+k);
  assert.equal(x.counters.pairs,totals.clear);
  assert.ok(nonnegative(x.counters.layout));
}

function checkTrajectory(x,s){
  assert.equal(x.opening.band,s.commander);
  assert.ok(typeof x.win==='boolean'&&typeof x.both==='boolean'&&(!x.both||x.win));
  assert.ok(x.rounds.length>0&&x.rounds.length<=15);
  assert.equal(x.formedRounds,x.rounds.filter(r=>r.formed).length);
  assert.equal(x.peakCore,Math.max(...x.rounds.map(r=>r.count)));
  assert.equal(x.target,x.bonds[s.main]??0);
  assert.equal(x.peak,Math.max(0,...Object.values(x.bonds)));
  for(const [i,r] of x.rounds.entries()){
    assert.equal(r.r,i+1);
    assert.ok(typeof r.formed==='boolean'&&typeof r.active==='boolean'&&(!r.formed||r.active));
    assert.ok(nonnegative(r.target)&&(r.active||r.target===0));
    assert.equal(r.count,r.members.length);
    assert.ok(r.members.every(n=>s.core.includes(n))&&new Set(r.members).size===r.members.length);
    assert.ok(r.uid.every(nonnegative)&&new Set(r.uid).size===r.uid.length&&r.uid.length>=r.count);
    const prev=x.rounds[i-1];
    assert.equal(r.retained,prev?prev.uid.filter(uid=>r.uid.includes(uid)).length:0);
    assert.equal(r.growth,prev?.active&&r.active&&r.retained>0?Math.max(0,r.target-prev.target):0);
  }
  checkMoves(x,s);
}

function verifyRow(row,s,model){
  assert.deepEqual(Object.keys(row.out).sort(),model?['base','full','learned']:['base','full']);
  const {base,full,learned}=row.out;
  assert.equal(base.first,null);
  assert.equal(base.changes.length,0);
  assert.equal(base.counters.layout,0);
  for(const v of Object.values(row.out)){
    assert.deepEqual(v.opening,base.opening);
    checkTrajectory(v,s);
  }
  const first=full.first;
  if(first){
    const c=full.changes[0];
    assert.ok(c&&c.r===first.r&&c.name===first.name&&c.kind===first.kind,'首个分歧与动作不符');
    assert.equal(c.step,first.step+Number(['clear','aim'].includes(c.kind)));
    assert.ok(first.x.length===features.length&&first.x.every(Number.isFinite));
    assert.equal(first.x[features.indexOf('round')],first.r);
    assert.equal(first.x[features.indexOf('court')],+(s.id==='court'));
    assert.equal(first.x[features.indexOf(first.kind)],1);
  }else assert.deepEqual(full,base,'无分歧时候选偏离基线');
  if(!model)return;
  const take=!!first&&rankScore(model,first.x)>threshold;
  assert.equal(!!learned.changes.length,take,'实际选择与模型评分不符');
  // A declined candidate still records the same first observation, but its
  // complete trajectory must be identical to the baseline.
  assert.deepEqual(learned,{...(take?full:base),first},'模型路径未逐项复现');
}

function loadSplit(dir,phase,plan,round,seen,model=null){
  assert.ok(plan.phase===phase&&Number.isSafeInteger(plan.n)&&plan.n>0&&plan.n<=300);
  assert.ok(plan.mode==='mode_single_20'&&plan.placement==='desktop-onnx'&&
    plan.weights==='econ-v0.3.0'&&plan.deploy===false);
  const rows=[],folder=join(dir,'rows');
  const stats={calls:0,layouts:0,restored:0,restoredSeeds:[]};
  const files=readdirSync(folder).filter(f=>f.startsWith(phase+'-')&&f.endsWith('.json'));
  assert.equal(files.length,2*plan.n,'记录数量不符 '+phase);
  for(const [j,s] of styles.entries())for(let i=0;i<plan.n;i++){
    const key=phase+'-'+s.id+'-'+i;
    const row=read(join(folder,key+'.json'));
    assert.ok(row.key===key&&row.id===s.id&&row.phase===phase,key);
    const first=2000000000+round*1000000+
      ['train','valid','test'].indexOf(phase)*200000+j*90000+i*250;
    assert.ok(!seen.has(row.seed)&&Number.isSafeInteger(row.seed)&&row.seed>=first&&row.seed<first+250,'种子重复或不在采样区间 '+key);
    seen.add(row.seed);
    verifyRow(row,s,model);
    for(const k of ['calls','layouts','restored']){
      assert.ok(nonnegative(row.stats[k]));
      stats[k]+=row.stats[k];
    }
    assert.ok(row.stats.calls>0&&row.stats.calls<=row.stats.layouts&&row.stats.restored<=row.stats.layouts);
    if(row.stats.restored)stats.restoredSeeds.push(row.seed);
    rows.push(row);
  }
  return {rows,stats};
}

export function audit(dir,phase='valid'){
  assert.ok(isAbsolute(dir)&&['valid','test'].includes(phase));
  const train=read(join(dir,'train.json')),holdout=read(join(dir,phase+'.json'));
  assert.match(train.id,/^squad-/);
  const round=squadIndex(train.id.slice('squad-'.length));
  if(/^squad-\d+$/.test(basename(dir)))assert.equal(basename(dir),train.id,'批次目录与训练记录不符');
  assert.equal(holdout.id,train.id);
  assert.equal(train.model,null);
  assert.deepEqual(holdout.sources,train.sources);
  verifySources(dir,train.sources,mandatory);
  const file=join(dir,'model.json');
  assert.equal(sha(file),holdout.model,'模型 SHA 不符');
  const model=validateRanker(read(file),features);
  assert.equal(model.specialist,tag);
  assert.equal(model.threshold,threshold);
  assert.equal(model.deployed,false);
  if(model.plan!==undefined)assert.equal(model.plan,train.id);
  if(model.supportedStyles!==undefined)assert.deepEqual(model.supportedStyles,ids);
  if(model.digests!==undefined)verifySources(dir,model.digests,[
    'tools/squad-fit.mjs','tools/train_relay.py','tools/train_silver_six.py','tools/train_lineup.py','lib/bond-ranker.mjs']);
  const seen=new Set();
  const source=loadSplit(dir,'train',train,round,seen);
  const examples=source.rows.filter(r=>r.out.full.first);
  assert.deepEqual(sorted(model.training.sourceSeeds),sorted(source.rows.map(r=>r.seed)));
  assert.deepEqual(sorted(model.training.seeds),sorted(examples.map(r=>r.seed)));
  assert.equal(model.training.rows,examples.length);
  if(model.styleCounts!==undefined)assert.deepEqual(model.styleCounts,
    Object.fromEntries(ids.map(id=>[id,examples.filter(r=>r.id===id).length])));
  const held=loadSplit(dir,phase,holdout,round,seen,model);
  // compareRelay expects the label 'valid'. Do not rewrite the original
  // rows or conflate an independent final test with the selection split.
  const valid=held.rows.map(r=>({...r,phase:'valid'}));
  const result=compareRelay(valid,model);
  const stylePass=Object.fromEntries(ids.map(id=>[id,compareRelay(valid.filter(r=>r.id===id),model).pass]));
  return {...result,pass:result.pass&&Object.values(stylePass).every(Boolean),stylePass,overallPass:result.pass,
    deployed:false,phase,modelSha256:holdout.model,train:source.rows.length,examples:examples.length,
    openings:held.rows.length,onnx:{train:source.stats,[phase]:held.stats}};
}
