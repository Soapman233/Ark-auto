// node tools/squad-shadow.mjs runs/desktop-lab/squad-3/model.json [session-dir ...]
// Offline only. Replay predictions against recorded observations. Never feed a
// hypothetical choice back into the next recorded state.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,existsSync,mkdirSync,readdirSync} from 'node:fs';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {registerHooks} from 'node:module';
import {createHash} from 'node:crypto';
import {isDeepStrictEqual} from 'node:util';
import {rankScore,validateRanker} from '../lib/bond-ranker.mjs';
import {threshold} from '../lib/relay-sequence.mjs';
import {buildShadow,loadEngine} from '../.runtime/ark-full/ArkHarness/bridge/sidecar.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const kit=join(root,'.runtime/ark-full/ArkHarness');
const lab=join(root,'runs/desktop-lab');
const json=f=>JSON.parse(readFileSync(f,'utf8').replace(/^\uFEFF/,''));
const hash=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const checkpoint=join(kit,'models/alpha-ark/econ-v0.3.0');
const style=json(join(root,'client/data/styles.json')).find(s=>s.id==='court');
const mode='mode_single_17';
const version='act3autochess@V3_1_1';
const round3=x=>Math.round(x*1000)/1000;
const phase=r=>r.decision==='prep'?'econ':['recruitment reward','pager reward'].includes(r.decision)?'offer':null;

// The unmodified bridge exports only the winner. Instrument its return in
// memory, after all normal legality filters and the original CPU forward.
export async function bridge(){
  const url=pathToFileURL(join(kit,'bridge/alpha_ark.mjs')).href+'?offline-squad';
  const hooks=registerHooks({load(path,ctx,next){
    const result=next(path,ctx);
    if(path!==url)return result;
    const src=Buffer.from(result.source).toString('utf8');
    const anchor='return { value, probability, action:';
    assert.equal(src.split(anchor).length,2);
    return {...result,source:src.replace(anchor,'return { candidates, logits, scoreLineup, value, probability, action:')};
  }});
  try{return (await import(url)).predict;}finally{hooks.deregister();}
}

async function policy(file){
  const dir=dirname(file),model=json(file),plan=json(join(dir,'train.json'));
  assert.match(plan.id,/^squad-[1-9][0-9]?$/);
  assert.equal(model.plan,plan.id);
  assert.equal(plan.mode,'mode_single_20');
  assert.equal(plan.weights,'econ-v0.3.0');
  assert.ok(model.supportedStyles.includes(style.id)&&model.threshold===threshold);
  const key='lib/squad-plan.mjs',source=join(root,key),stored=join(lab,plan.id,'src',key);
  const use=hash(source)===plan.sources[key]?source:stored;
  assert.equal(hash(use),plan.sources[key],'训练策略文件不匹配');
  for(const k of ['lib/relay-sequence.mjs','lib/preset-policy.mjs','lib/preset-formation.mjs','lib/keepers-layout.mjs','client/data/styles.json']){
    if(plan.sources[k])assert.equal(hash(join(root,k)),plan.sources[k],k);
  }
  const url=pathToFileURL(source).href+'?offline='+plan.sources[key];
  const archived=new Map();
  for(const helper of ['lib/squad-command.mjs','lib/squad-links.mjs','lib/court-layout.mjs']){
    if(!plan.sources[helper])continue;
    const path=join(root,helper);
    if(hash(path)===plan.sources[helper])continue;
    const backup=join(dir,'src',helper);
    assert.equal(hash(backup),plan.sources[helper],helper);
    archived.set(pathToFileURL(path).href,backup);
  }
  const hooks=registerHooks({load(path,ctx,next){
    if(path===url)return {format:'module',shortCircuit:true,source:readFileSync(use,'utf8')};
    if(archived.has(path))return {format:'module',shortCircuit:true,source:readFileSync(archived.get(path),'utf8')};
    return next(path,ctx);
  }});
  try{
    const {features,tag,create}=await import(url);
    assert.equal(model.specialist,tag);
    validateRanker(model,features);
    return {model,create};
  }finally{hooks.deregister();}
}

export function defaultSessions(){
  const dir=join(process.env.LOCALAPPDATA??'','ArkAuto/packs/98C1E773B87DF0AF/runs/desktop');
  if(!existsSync(dir))return [];
  return readdirSync(dir).sort().map(s=>join(dir,s)).filter(folder=>{
    const f=join(folder,'request.json');
    if(!existsSync(f))return false;
    const req=json(f);
    return req.mode==='solo'&&req.modeId===mode&&req.device==='adb'&&req.style===style.id;
  });
}

function history(dir){
  const req=json(join(dir,'request.json'));
  assert.ok(req.mode==='solo'&&req.modeId===mode&&req.device==='adb'&&req.style===style.id);
  const path=join(dir,'live/alpha-ark/game00/decisions.jsonl');
  return readFileSync(path,'utf8').trim().split(/\r?\n/).map((s,i)=>({...JSON.parse(s),line:i+1}));
}

export function times(arr){
  const a=[...arr].sort((x,y)=>x-y);
  if(!a.length)return {n:0};
  const pct=q=>round3(a[Math.ceil(a.length*q)-1]);
  return {n:a.length,p50:pct(.5),p95:pct(.95),max:pct(1)};
}

// AlphaBackend.decide increments the proposal counters immediately. Only
// Live._receipt increments actions: reward submissions log separately.
export function context(){
  const stats={buys:0,sells:0,refreshes:0,steps:0},fielded=[],benched=[];
  let frozen=false;
  return {
    get:()=>({stats:{...stats},fielded:[...fielded],benched:[...benched],frozen}),
    record(r){
      const a=r.alphaArk.action;
      if(a.kind==='field')fielded.push(a.uid);
      if(a.kind==='bench')benched.push(a.uid);
      if(a.kind==='buy')stats.buys++;
      if(a.kind==='sell')stats.sells++;
      if(a.kind==='refresh')stats.refreshes++;
      if(r.command?.name==='freeze')frozen=true;
      if(phase(r)==='econ'&&a.kind!=='end'&&'result' in r)stats.steps++;
    }
  };
}

export function blockers(r){
  const S=r.state?.self,M=r.state?.match;
  if(!S||!M||!r.alphaArk?.action||!('result' in r))return ['incomplete'];
  const errors=[];
  if(r.state.config?.modeId!==mode||r.round!==M.round||!M.stageId)errors.push('match');
  for(const k of ['lp','funds','deployCount','deployCap'])if(!Number.isFinite(S[k]))errors.push(k);
  for(const k of ['board','hand','temp','bonds','nextEnemies'])if(!Array.isArray(S[k]))errors.push(k);
  if(!Array.isArray(M.disabledBonds)||!S.bandId||!M.bossId)errors.push('matchInputs');
  if(!Array.isArray(S.shop?.slots)||!Number.isFinite(S.shop?.level))errors.push('shop');
  if(phase(r)==='econ'&&!S.deployTiles)errors.push('tiles');
  if(phase(r)==='offer'&&!Array.isArray(S.shop?.rewardOffer?.slots))errors.push('offer');
  if(Array.isArray(S.board)&&S.board.filter(p=>p?.kind==='chess').length!==S.deployCount)errors.push('deployment');
  return errors;
}

// The end receipt stores the ONNX roster's proposed squares and facings.
// Validate one-to-one correspondence before reconstructing that projection.
export function placed(state,result){
  const rows=result?.layout?.board;
  if(!result?.ready?.submitted||!Array.isArray(rows)||result.layout.round!==state.match.round||
    result.layout.stageId!==state.match.stageId||result.sidecar?.ops?.length)return null;
  const byUid=new Map(rows.map(q=>[q.uid,q]));
  const original=state.self.board.filter(Boolean);
  if(byUid.size!==rows.length||rows.length!==original.filter(p=>p.kind==='chess').length)return null;
  const board=[],seen=new Set();
  for(const p of original){
    let next=p;
    if(p.kind==='chess'){
      const q=byUid.get(p.uid);
      if(!Array.isArray(q?.to)||q.to.length!==2||!q.to.every(Number.isInteger)||
        !['RIGHT','UP','DOWN','LEFT'].includes(q.dir))return null;
      next={...p,row:q.to[0],col:q.to[1],dir:q.dir};
      byUid.delete(p.uid);
    }
    const key=next.row+','+next.col;
    if(seen.has(key))return null;
    seen.add(key);board.push(next);
  }
  return {...state,self:{...state.self,board}};
}

export function checkFirst(q,row,where,rounds,e,model){
  const blocked=[...e.blockers];
  if(row.round>1&&rounds.filter(v=>v.r===row.round-1).length!==1)blocked.push('previousRound');
  const first={session:e.session,line:row.line,round:row.round,where,kind:q.kind,name:q.name,blockers:blocked};
  if(blocked.length)return first;
  const score=rankScore(model,q.x);
  return {...first,score,take:score>model.threshold,x:q.x};
}

const accuracy=(r,p)=>({action:isDeepStrictEqual(r.alphaArk.action,p.action),count:r.alphaArk.count===p.count,
  probability:Math.abs(r.alphaArk.probability-p.probability)<1e-6,value:Math.abs(r.alphaArk.value-p.value)<1e-6});
function summarize(events,kind){
  const rows=events.filter(e=>e.phase===kind);
  const count=f=>rows.filter(f).length;
  return {n:rows.length,reconstructed:count(e=>e.base!=null),action:count(e=>e.base?.action),count:count(e=>e.base?.count),
    probability:count(e=>e.base?.probability),value:count(e=>e.base?.value),exact:count(e=>e.base&&Object.values(e.base).every(Boolean)),
    deploymentMismatch:count(e=>e.blockers.includes('deployment')),complete:count(e=>!e.blockers.length)};
}

export async function shadow(modelFile,dirs=defaultSessions()){
  assert.ok(dirs.length,'需要已保存的 MuMu 单人 N17 会话目录');
  const {model,create}=await policy(modelFile);
  process.env.ARK_ENGINE_VERSION=version;
  const E=await loadEngine(join(kit,'engines/newsim-lifted'));
  assert.equal(E.data.config.version.id,version);
  const predict=await bridge();
  const events=[],sessions=[],timing={rebuild:[],predict:[],rebuildAndPredict:[],specialist:[],layout:[],ranking:[]};
  const unread={},inc=k=>unread[k]=(unread[k]??0)+1;
  let cold;
  for(const dir of dirs){
    const all=history(dir);
    if(!all.some(phase))continue;
    const session=sessions.length+1,rounds=[],changes=[];
    let control,ctx,rnd,first=null,stopped=false,missingCore=null,broken=false;
    function detect(r,e,where){
      const q=control.metrics().first;
      if(!q||first)return;
      first=checkFirst(q,r,where,rounds,e,model);
      // All subsequent observations still belong to the recorded path.
      stopped=true;
    }
    for(const r of all){
      const ph=phase(r);
      if(!ph)continue;
      const e={session,line:r.line,round:r.round,phase:ph,blockers:blockers(r)};
      events.push(e);
      if(r.round!==rnd){rnd=r.round;ctx=context();broken=false;}
      if(broken)e.blockers.push('history');
      if(e.blockers.some(k=>k!=='deployment')){stopped=true;broken=true;continue;}
      const S=r.state.self;
      for(const k of ['board','hand','temp','bonds','lp','funds','nextEnemies']){
        if(r.state.unread?.includes('self.'+k))inc('self.'+k);
      }
      if(!S.nextEnemies?.length)inc('noWavePreview');
      const started=performance.now();
      const sh=buildShadow(E,r.state,{encodingOnly:true});
      try{
        if(missingCore===null){
          const available=new Set([...sh.m.pool.entries.keys()].map(k=>sh.m.gd.chess(k).name));
          missingCore=style.core.filter(n=>!available.has(n));
        }
        const t=performance.now();
        const p=await predict(E,sh,{path:checkpoint,state:r.state,phase:ph,...ctx.get()});
        const end=performance.now();
        e.base=accuracy(r,p);
        if(!Object.values(e.base).every(Boolean))e.blockers.push('parity');
        if(!cold)cold={rebuild:round3(t-started),predict:round3(end-t)};
        else{timing.rebuild.push(t-started);timing.predict.push(end-t);timing.rebuildAndPredict.push(end-started);}
        ctx.record(r);
        if(stopped)continue;
        // 'full' exposes the same first proposal without scoring the fallback
        // for a missing previous round. checkFirst scores complete inputs only.
        control??=create(style,'full',changes,rounds,model,p.scoreLineup);
        const i=p.logits.indexOf(Math.max(...p.logits));
        const pickStart=performance.now();
        const decision=control.pick(sh.m,sh.ps,p.candidates,p.logits,i);
        timing.specialist.push(performance.now()-pickStart);
        e.checked=true;
        detect(r,e,'economic');
        if(decision!==i&&!first){e.blockers.push('desktopPreference');stopped=true;}
        if(stopped||p.action.kind!=='end')continue;
        const state=placed(r.state,r.result);
        if(!state){e.blockers.push('layout');stopped=true;continue;}
        const layout=buildShadow(E,state,{encodingOnly:true});
        try{
          const t0=performance.now();
          control.layout(layout.m,layout.ps);
          timing.layout.push(performance.now()-t0);
          e.layout=true;
          detect(r,e,'layout');
        }finally{layout.m.dispose();}
      }finally{sh.m.dispose();}
    }
    sessions.push({session,first,layouts:rounds.length,missingCore});
  }
  const probes=sessions.flatMap(s=>s.first?.x?[s.first]:[]);
  for(const q of probes)for(let i=0;i<100;i++){
    const start=performance.now();
    const value=rankScore(model,q.x);
    timing.ranking.push(performance.now()-start);
    assert.equal(value,q.score);
  }
  assert.ok(events.length,'未找到整备或奖励回执');
  return {batch:model.plan,model:hash(modelFile),mode,style:style.id,deployed:false,scored:probes.length,
    prep:summarize(events,'econ'),offers:summarize(events,'offer'),unread,sessions,cold,
    latencyMs:Object.fromEntries(Object.entries(timing).map(([k,v])=>[k,times(v)])),events};
}
export function render(report){
  const {batch,prep,offers,scored,latencyMs,sessions}=report;
  const line=(name,x)=>'| '+[name,x.n,x.action,x.count,x.probability,x.value,x.deploymentMismatch].join(' | ')+' |';
  const time=(name,x)=>'| '+[name,x.n,x.p50??'—',x.p95??'—',x.max??'—'].join(' | ')+' |';
  const rows=['# '+batch+' 单人 N17 离线回放','',
    '本次只验证历史 MuMu 整备与奖励日志能否重建。候选训练目标为单人 N20，本报告不代表通关率、实机操作成功率或多人倒计时表现。','',
    '| 记录 | 总数 | 动作一致 | 候选数一致 | 概率一致 | 价值一致 | 部署数不符 |',
    '|---|---:|---:|---:|---:|---:|---:|',line('整备',prep),line('奖励',offers),'',
    '使用 ArkHarness 的 buildShadow 和原版 AlphaArk 0.3.0 候选过滤、编码、CPU 推理。概率和价值的绝对误差均要求小于 0.000001。候选数和动作来自保存的回执，日志没有保存完整候选列表或原始 logits，无法逐项比对。','',
    '## 专项策略',''];
  for(const s of sessions){
    const q=s.first,why=q?.blockers.map(k=>({previousRound:'缺少上一回合整备末生命值',deployment:'部署数量不符',parity:'底模回放不一致'}[k]??k));
    const decision=q?'第 '+q.round+' 回合出现首个分歧（'+q.name+'，'+q.kind+'）。'+(why.length?'未评分，'+why.join('、')+'。':
      '得分 '+q.score.toFixed(4)+'，'+(q.take?'建议采纳。':'建议维持原有动作。')):'记录范围内未出现分歧。';
    rows.push('- 第 '+s.session+' 段重建 '+s.layouts+' 次整备末拟定站位。'+decision+
      (s.missingCore?.length?'常规卡池缺少'+s.missingCore.join('、')+'。':''));
  }
  rows.push('','各段独立重置。首个分歧后只复核原底模，后续画面属于历史路径。可评分的首个分歧共 '+scored+' 条。录制时标为 unread 的字段如棋盘、手牌、临时区、盟约和敌情可能来自跟踪账本、推导或本机重建，不能证明画面识别完全正确。整备末仅投影已提交回执里的目标站位，缺少操作后截图的一致性证据。','',
    '## 本机耗时（毫秒）','',
    '| 环节 | 次数 | P50 | P95 | 最大值 |','|---|---:|---:|---:|---:|',
    time('状态重建',latencyMs.rebuild),time('底模预测',latencyMs.predict),time('重建加预测',latencyMs.rebuildAndPredict),
    time('专项经济提案',latencyMs.specialist),time('专项站位提案',latencyMs.layout),time('已记录特征重复评分',latencyMs.ranking),'',
    '首帧重建 '+report.cold.rebuild+' 毫秒，底模加载与预测 '+report.cold.predict+' 毫秒，未计入热态分位数。每个有效专项输入重复评分 100 次。耗时不含截图、OCR、ADB、设备执行和站位 ONNX 推理。','');
  return rows.join('\n');
}
if(process.argv[1]===fileURLToPath(import.meta.url)){
  const [file,...sessions]=process.argv.slice(2);
  const report=await shadow(resolve(file??join(lab,'squad-3/model.json')),sessions.length?sessions:defaultSessions());
  const dir=join(lab,'squad-shadow');
  mkdirSync(dir,{recursive:true});
  const name=report.batch+(sessions.length?'-custom':'');
  writeFileSync(join(dir,name+'.json'),JSON.stringify(report,null,2)+'\n');
  writeFileSync(join(dir,name+'.md'),render(report));
  const {events,...summary}=report;
  console.log(JSON.stringify(summary));
}
