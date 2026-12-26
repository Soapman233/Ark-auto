// One local, line-delimited JSON session per game. This module only proposes
// actions. The calling adapter owns command checks, receipts, and aborts.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {registerHooks} from 'node:module';
import {createInterface} from 'node:readline';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {isDeepStrictEqual as equal} from 'node:util';
import {rankScore,validateRanker} from '../lib/bond-ranker.mjs';
import {loadEngine,buildShadow} from '../.runtime/ark-full/ArkHarness/bridge/sidecar.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const kit=join(root,'.runtime/ark-full/ArkHarness');
const work=join(root,'runs/desktop-lab/squad-10');
const checkpoint=join(kit,'models/alpha-ark/econ-v0.3.0');
const trainedMode='mode_single_20',version='act3autochess@V3_1_1';
const frozen='660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17';
const read=p=>JSON.parse(readFileSync(p,'utf8').replace(/^\uFEFF/,''));
const hash=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const ms=t=>Math.round((performance.now()-t)*1000)/1000;
const integer=x=>Number.isSafeInteger(x)&&x>=0;
const directions=['UP','RIGHT','DOWN','LEFT'];
const modes=['mode_single_18',trainedMode];

export function verified(style){
  const plan=read(join(work,'valid.json')),report=read(join(work,'valid-result.json'));
  const modelFile=join(work,'model.json');
  assert.ok(plan.id==='squad-10'&&plan.mode===trainedMode&&plan.weights==='econ-v0.3.0'&&plan.phase==='valid');
  assert.ok(plan.model===frozen&&report.modelSha256===frozen&&hash(modelFile)===frozen,'model digest mismatch');
  assert.ok(report.pass&&report.overallPass&&report.stylePass[style],'unqualified style');
  for(const f of ['valid-package-commands.json','valid-package-trace-commands.json']){
    const check=read(join(work,f));
    assert.ok(check.modelSha256===frozen&&check.packaged&&check.complete&&!check.blocked.length&&
      check.stats[style].adopted===report.byStyle[style].learned.changed,'command preflight failed');
  }
  for(const key of ['lib/squad-plan.mjs','lib/squad-command.mjs','lib/squad-links.mjs','lib/relay-sequence.mjs',
    'lib/preset-policy.mjs','lib/preset-formation.mjs','lib/court-layout.mjs','lib/keepers-layout.mjs',
    'client/data/styles.json','.runtime/ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0',
    '.runtime/ark-full/ArkHarness/models/alpha-ark/placement.onnx','.runtime/ark-full/ArkHarness/models/alpha-ark/scorer.onnx',
    '.runtime/ark-full/ArkHarness/harness/adapters/alpha_layout.py']){
    assert.equal(hash(join(root,key)),plan.sources[key],key);
  }
  const model=read(modelFile);
  assert.equal(hash(join(root,'lib/bond-ranker.mjs')),model.digests['lib/bond-ranker.mjs']);
  assert.ok(model.plan===plan.id&&model.threshold===.25&&model.supportedStyles.includes(style));
  return model;
}

// Observe the original policy's actual desktop pick and allow() boundary.
// The loaded source remains unchanged on disk. The only additional output
// from the original tokenizer/forward is the legal list, logits and scorer.
async function load(mode){
  const policy=pathToFileURL(join(root,'lib/squad-plan.mjs')).href+'?trial10';
  const backend=pathToFileURL(join(kit,'bridge/alpha_ark.mjs')).href+'?trial10='+mode;
  const hook=registerHooks({load(url,ctx,next){
    const result=next(url,ctx);
    if(url!==backend&&url!==policy)return result;
    let source=Buffer.from(result.source).toString('utf8');
    const inject=(key,value)=>{
      assert.equal(source.split(key).length,2,'unexpected adapter source: '+key);
      source=source.replace(key,value);
    };
    if(url===backend){
      inject("ECON_MODE: 'mode_single_20'","ECON_MODE: '"+mode+"'");
      inject('return { value, probability, action:','return { candidates, logits, scoreLineup, value, probability, action:');
    }else{
      inject('model,score){','model,score,trace){');
      inject('let i=orig;','let i=orig;trace.desktop=cands[orig].act;');
      inject('    return enabled;',`    if(enabled)trace.commands.push(commandPair(ps,q,base,candidate));
    return enabled;`);
    }
    return {...result,source};
  }});
  try{return {...await import(policy),...await import(backend)};}finally{hook.deregister();}
}

export function stateErrors(state,mode,phase){
  const m=state?.match,s=state?.self,errors=[];
  if(!m||!s)return ['missingState'];
  if(state.config?.modeId!==mode)errors.push('mode');
  if(!integer(m.round)||m.round<1||m.round>15||!m.stageId||!m.bossId||!s.bandId||
     !Array.isArray(m.disabledBonds))errors.push('match');
  if(!['econ','offer','layout'].includes(phase))errors.push('phase');
  for(const key of ['lp','funds','deployCount','deployCap'])if(!integer(s[key]))errors.push(key);
  if(s.lp===0||s.deployCap===0||s.deployCount>s.deployCap)errors.push('deadOrOverCap');
  for(const key of ['hand','temp','board','bonds','nextEnemies'])if(!Array.isArray(s[key]))errors.push(key);
  if(!integer(s.shop?.level)||!Array.isArray(s.shop?.slots))errors.push('shop');
  if(phase==='offer'&&!Array.isArray(s.shop?.rewardOffer?.slots))errors.push('offer');
  if(phase!=='offer'&&(!s.deployTiles||typeof s.deployTiles!=='object'))errors.push('tiles');
  if(errors.length)return errors;
  if(s.hand.length!==10||s.temp.length<5)errors.push('slots');
  if(s.board.filter(p=>p?.kind==='chess').length!==s.deployCount)errors.push('deployment');
  const owned=[...s.board,...s.hand,...s.temp].filter(Boolean);
  if(owned.some(p=>!integer(p.uid)||!p.id)||new Set(owned.map(p=>p.uid)).size!==owned.length)errors.push('uid');
  const tiles=new Set();
  for(const p of s.board.filter(Boolean)){
    const key=p.row+','+p.col;
    // Merging can temporarily clear orientation in an economic snapshot.
    // A post-placement snapshot must always provide the actual direction.
    if(!integer(p.row)||!integer(p.col)||tiles.has(key)||
      p.kind==='chess'&&(phase==='layout'||p.dir!=null)&&!directions.includes(p.dir))errors.push('board');
    tiles.add(key);
  }
  return [...new Set(errors)];
}

export function matchesPrediction(actual,expected){
  return !!expected&&expected.ok!==false&&equal(actual.action,expected.action)&&actual.count===expected.count&&
    ['probability','value'].every(k=>Number.isFinite(expected[k])&&Math.abs(actual[k]-expected[k])<1e-6);
}

export function matchesDesktop(act,req){
  if(!equal(act,req.desktopAction??req.alphaArk?.action))return false;
  const cmd=req.desktopCommand;
  if(!cmd)return true;
  switch(act.kind){
    case 'offer':case 'buy':return cmd.name===(act.kind==='offer'?'reward':'buy')&&cmd.slot===act.idx;
    case 'sell':return cmd.name==='sell'&&cmd.uid===act.uid;
    case 'field':case 'bench':return cmd.name==='move'&&cmd.uid===act.uid&&equal(cmd.to,act.to)&&cmd.dir==='RIGHT';
    case 'equip':return cmd.name==='equip'&&cmd.itemUid===act.item&&cmd.targetUid===act.target;
    case 'refresh':case 'level':case 'end':case 'freeze':return cmd.name===act.kind;
    default:return false;
  }
}

function predictArgs(req){
  const {stats,fielded,benched,frozen}=req;
  assert.ok(['buys','sells','refreshes','steps'].every(k=>integer(stats?.[k]))&&
    [fielded,benched].every(a=>Array.isArray(a)&&a.every(integer))&&typeof frozen==='boolean','missing before-decision context');
  return {path:checkpoint,state:req.state,phase:req.phase,stats,fielded,benched,frozen};
}

export async function openSession(styleId,mode){
  assert.ok([...modes,'mode_single_17'].includes(mode),'unsupported mode');
  assert.ok(['court','leithanien'].includes(styleId),'unsupported style');
  const model=verified(styleId);
  const style=read(join(root,'client/data/styles.json')).find(s=>s.id===styleId);
  process.env.ARK_ENGINE_VERSION=version;
  const E=await loadEngine(join(kit,'engines/newsim-lifted'));
  assert.equal(E.data.config.version.id,version);
  process.env.SP_REPO=E.enginePath;
  process.env.ECON_MODE=mode;
  process.env.ECON_VERSION=version;
  const {predict,features,tag,create}=await load(mode);
  assert.equal(tag,model.specialist);
  validateRanker(model,features);
  const rounds=[],changes=[],trace={commands:[]};
  let previous=0,identity=null,first=null,scorer,halt=null,taintedRound=0;
  const control=create(style,'learned',changes,rounds,model,(...args)=>scorer(...args),trace);
  const meta={batch:model.plan,modelSha256:frozen,style:styleId,mode,trainedMode,threshold:model.threshold};
  return async req=>{
    const start=performance.now(),phase=req?.phase,state=req?.state,r=state?.match?.round;
    const result={...meta,ok:true,phase,round:r,scored:false,take:false,action:null,commands:[],baseline:null};
    const finish=(...problems)=>{
      const blocked=[...new Set(problems)];
      if(blocked.length||!result.ok){
        result.take=false;result.action=null;result.commands=[];
      }
      return {...result,blocked,readOnly:!!blocked.length,first,ms:ms(start)};
    };
    if(phase==='abort')halt='abort';
    if(halt){result.ok=false;return finish(halt);}
    if(phase==='ping')return finish(...(modes.includes(mode)?[]:['shadowOnly']));
    const errors=stateErrors(state,mode,phase);
    if(errors.length){
      if(errors.includes('mode')||first)halt='unsafeHistory';
      if(integer(r))taintedRound=r;
      return finish(...errors);
    }
    const s=state.self,m=state.match;
    const key=[m.stageId,m.bossId,s.bandId,[...m.disabledBonds].sort()];
    identity??=key;
    if(!equal(identity,key)||r<previous||r===rounds.at(-1)?.r){
      halt='gameOrSequenceChanged';return finish(halt);
    }
    previous=r;
    let shadow;
    try{
      shadow=buildShadow(E,state,{encodingOnly:true});
      const {m:game,ps}=shadow;
      assert.equal(game.gd.modeId,mode);
      assert.equal(game.round,r);
      result.engineMode=game.gd.modeId;
      result.unread=(state.unread??[]).filter(k=>['self.lp','self.funds','self.board','self.bonds','self.hand','self.temp','self.nextEnemies'].includes(k));
      result.unknownDirection=s.board.filter(p=>p?.kind==='chess'&&!p.dir).map(p=>p.uid);
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      const missingCore=style.core.filter(n=>!pool.has(n));
      result.missingCore=missingCore;
      const blocked=[];
      if(!modes.includes(mode))blocked.push('shadowOnly');
      if(s.bandId!==style.commander)blocked.push('commander');
      if(!game.bondPlayable(style.main))blocked.push('mainInactive');
      if(missingCore.length)blocked.push('coreMissing');
      if(taintedRound===r)blocked.push('history');
      if(!ps.tempEmpty)blocked.push('overflow');
      if(r>1&&rounds.at(-1)?.r!==r-1)blocked.push('previousRound');
      trace.commands=[];trace.desktop=null;
      const oldLayout=control.metrics().counters.layout;
      if(phase==='layout'){
        if(!scorer&&r>=9){
          scorer=(await import(pathToFileURL(join(kit,'engines/alpha-ark/training/econ/score7.mjs')).href)).scoreLineup;
        }
        control.layout(game,ps);
        result.layout=rounds.at(-1);
        if(control.metrics().counters.layout!==oldLayout)blocked.push('unverifiedFullLayout');
      }else{
        const t=performance.now();
        const p=await predict(E,shadow,predictArgs(req));
        result.predictMs=ms(t);
        scorer=p.scoreLineup;
        const {action,value,probability,count}=p,matched=matchesPrediction(p,req.alphaArk);
        const best=p.logits.indexOf(Math.max(...p.logits));
        const index=control.pick(game,ps,p.candidates,p.logits,best);
        const desktop=trace.desktop,desktopMatched=matchesDesktop(desktop,req);
        result.baseline={action,value,probability,count,matched,desktop,desktopMatched};
        if(!matched)blocked.push('baselineMismatch');
        if(!desktopMatched)blocked.push('desktopMismatch');
        if(!matched||!desktopMatched)taintedRound=r;
        if(trace.commands.length){
          assert.equal(trace.commands.length,1);
          assert.ok(equal(p.candidates[index].act,trace.commands[0].candidate));
        }
      }
      const q=control.metrics().first;
      if(q&&!first){
        const {x,step,kind,name}=q;
        const t=performance.now(),score=rankScore(model,x);
        result.scoreMs=ms(t);result.scored=true;
        first={r,step,kind,name,x,score,take:score>model.threshold};
        assert.equal(first.take,trace.commands.length>0);
      }
      if(blocked.length&&first?.take)halt='blockedTrajectory';
      if(trace.commands.length){
        result.take=true;
        result.commands=trace.commands;
        result.action=trace.commands[0].candidate;
      }
      return finish(...blocked);
    }catch(error){
      result.ok=false;result.error=String(error.message).slice(0,300);
      halt='runtimeError';return finish(halt);
    }finally{shadow?.m.dispose();}
  };
}

if(process.argv[1]===fileURLToPath(import.meta.url)){
  const handle=await openSession(process.argv[2],process.argv[3]);
  for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})){
    let output;
    try{output=await handle(JSON.parse(line));}
    catch{output=await handle({phase:'abort'});}
    process.stdout.write(JSON.stringify(output)+'\n');
  }
}
