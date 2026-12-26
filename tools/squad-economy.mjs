// Executable four-seat comparison. Local in-memory Match, Python CPU ONNX,
// desktop movement planner, and a virtual estimate of elapsed time per action.
// No controller, game client, Windows input, or external account.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,existsSync,mkdirSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {registerHooks} from 'node:module';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {Worker,workerData,isMainThread,parentPort} from 'node:worker_threads';
import {checkHoldout,rankScore} from '../lib/bond-ranker.mjs';
import {version} from '../lib/study.mjs';
import {required} from '../lib/preset-policy.mjs';
import {inferenceMemo} from '../lib/seven-cache.mjs';
import {createGuard,layoutSeconds} from '../lib/squad-joint-guard.mjs';
import {metrics,firstRead,fixed,actionCost,actionReserve,windowFor,selectExit,cleanBoard,packetFor,executePlan} from '../lib/joint-economy.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const source=join(root,'.runtime/ark-full/ArkHarness');
const old=join(root,'runs/desktop/assessment039/model/95c2fe431e00');
const load=p=>JSON.parse(readFileSync(p,'utf8'));
const digest=x=>createHash('sha256').update(x).digest('hex');
const modes={court:['mode_multi_normal',286300000,36],leithanien:['mode_multi_funny',286350000,24]};
const paths=['tools/squad-economy.mjs','lib/joint-economy.mjs','tools/desktop_economy_replay.py',
             'lib/squad-joint-guard.mjs','tools/desktop_clock.py','lib/relay-coop.mjs','client/data/joint-reserves.json',
             'runs/desktop-lab/squad-10/model.json','.runtime/alpha/training/demo/upeval_ai.mjs',
             'lib/preset-policy.mjs','lib/squad-plan.mjs','client/data/styles.json','tools/desktop_economy.py',
             '.runtime/ark-full/ArkHarness/harness/planning/layout.py'];
export const signature=Object.fromEntries(paths.map(p=>[p,digest(readFileSync(join(root,p)))]));
export const runDir=join(root,'runs/desktop/assessment040/simulation',digest(JSON.stringify(signature)).slice(0,12));
const arms=['standard','planned','specialist'];

async function setup(styleId,mode,buffer){
  const {getVersionData,setData}=await import('../.runtime/engine/server/data.js');
  const {rememberOfficialBounds}=await import('../.runtime/engine/shared/plugins/officialBounds.js');
  const data=getVersionData(version);setData(data);rememberOfficialBounds(data);
  const rules=data.config.modes[mode],style=load(join(root,'client/data/styles.json')).find(s=>s.id===styleId);
  const model=load(join(root,'runs/desktop-lab/squad-10/model.json'));
  const {Match}=await import('../.runtime/engine/server/match/Match.js');
  const {VirtualScheduler}=await import('../.runtime/engine/server/match/scheduler.js');
  const {runMatch}=await import('../.runtime/engine/tools/ai/run-match.mjs');
  process.env.SP_REPO=join(root,'.runtime/engine');
  const loader=new URL('../lib/relay-coop.mjs?economy',import.meta.url).href;
  const player=new URL('../.runtime/alpha/training/demo/upeval_ai.mjs',import.meta.url).href;
  const plan=new URL('../lib/squad-plan.mjs?economy',import.meta.url).href;
  // The frozen sources stay on disk. Replace only the local adapter's legacy
  // layout stage; the same controller drives all three comparison arms.
  const hook=registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(![loader,player,plan].includes(url))return r;
    let code=Buffer.from(r.source).toString();
    function change(a,b){assert.equal(code.split(a).length,2,a);code=code.replace(a,b);}
    if(url===player){
      assert.equal(digest(code),'5ac5816819951db215dcbaafb873519d270dae87cd3eb7b3726f0fdf7947394b');
      change('yield* layoutOnly(m, ps);','globalThis.relay.plan(m,ps,genState,genCheck,isBoss);');
    }else if(url===loader){
      assert.equal(digest(code),'480368d272deb7b93fa2675145f858b3323b01d365a92b1bdbc554892383e512');
      change("const modeId='mode_multi_abyss';","const modeId='"+mode+"';");
      change('async function loadAI(data,gpu)','export async function loadAI(data,gpu)');
    }else{
      assert.equal(digest(code),'53d931e1ec73550c6ed92a17c395883ad4ad2388f617afdedf404edb76abb926');
      change('model,score){','model,score,guard){');
      change('    return enabled;', '    if(enabled&&!guard.allow(m,ps,q,base,candidate))enabled=false;\n    return enabled;');
      change('if(enabled&&m.round>=','if(enabled&&guard.canLayout()&&m.round>=');
      change('counters.layout+=finishCourt(ps);','if(guard.formation(m))counters.layout+=finishCourt(ps);');
    }
    return {...r,source:code};
  }});
  let ai,create;
  try{
    ({create}=await import(plan));
    ai=await (await import(loader)).loadAI(data,null);
  }finally{hook.deregister();}
  const {scoreLineup}=await import('../.runtime/alpha/training/econ/score7.mjs');
  const size=new Int32Array(buffer,0,1);
  function request(packet){
    Atomics.store(size,0,0);
    parentPort.postMessage({packet});
    if(Atomics.wait(size,0,0,45000)==='timed-out')throw Error('local placement worker timed out');
    const response=JSON.parse(Buffer.from(buffer,4,Atomics.load(size,0)).toString());
    if(response.error)throw Error(response.error);
    return response;
  }
  async function play(seed,arm){
    const logs=[],changes=[],rounds=[],errors=[];
    let current=null,end,left=0,includedRewards=0;
    const guard=createGuard(style,()=>({left,reserve:current.reserve}));
    const estimate=arm==='standard'?actionCost:actionReserve;
    const allow=guard.allow;
    guard.allow=(m,ps,q,base,candidate)=>{
      if(candidate&&left<=current.reserve+estimate(ps,candidate))return false;
      return allow(m,ps,q,base,candidate);
    };
    guard.canLayout=()=>['full','short'].includes(current.layout);
    const policy=create(style,arm==='specialist'?'learned':'base',changes,rounds,model,scoreLineup,guard);
    const debit=seconds=>{left=fixed(left-seconds);};
    globalThis.relay={band:style.commander,pick(m,ps,cands,logits,best){
      assert.equal(ps.seat,0);
      const r=m.round,cfg=rules.rounds[r];
      if(current?.round!==r){
        left=fixed(cfg.prepTime-firstRead);includedRewards=0;
        current={round:r,limit:cfg.prepTime,reserve:cfg.isBoss?26:12,actions:[],steps:0};
        logs.push(current);
      }
      const raw=cands[best].act,stop=cands.findIndex(c=>c.act.kind==='end');
      const canEnd=stop>=0&&ps.deployCount>0&&!ps.offers?.length&&!ps.tempBlocksReady;
      const test=(act,early)=>{
        const w=windowFor(ps.deployCap,!!cfg.isBoss,estimate(ps,act));
        return selectExit(left,w,early,cleanBoard(ps,act,style));
      };
      let reason=canEnd?test(raw,arm!=='standard'):null;
      if(canEnd&&arm!=='standard'&&['buy','sell','refresh','level','freeze'].includes(raw.kind)){
        const t=windowFor(ps.deployCap,!!cfg.isBoss,estimate(ps,raw));
        if(left>t.end&&left<=t.next){
          (current.windows??=[]).push({left,act:raw.kind,cost:estimate(ps,raw),cap:ps.deployCap,deployed:ps.deployCount,
            handFree:ps.hand.includes(null),slotCount:ps.hand.length,temporary:ps.temp.filter(Boolean).length,
            summons:[...ps.board.values(),...ps.hand].filter(p=>p&&p.kind!=='chess').length,eligible:reason==='early'});
        }
      }
      let index=best;
      if(!reason){
        const n=changes.length;
        index=policy.pick(m,ps,cands,logits,best);
        const changed=n!==changes.length;
        if(!changed&&index!==best&&canEnd&&test(cands[index].act,arm!=='standard')){
          index=best;
          current.overrideSkipped=true;
        }
      }
      if(reason)index=stop;
      const act=cands[index].act;
      if(act.kind==='end'){
        current.exit=reason||'natural';
        current.original=raw.kind;
        current.beforeEnd=left;
        current.cap=ps.deployCap;
        current.deployed=ps.deployCount;
        current.nextCost=estimate(ps,raw);
        if(reason&&current.nextCost>actionCost(ps,raw)){
          const part=raw.kind==='equip'?ps.find(raw.item)?.piece:
            raw.kind==='sell'?ps.find(raw.uid)?.piece:ps.shop.slots[raw.idx];
          current.chainStop={id:part?.id,base:actionCost(ps,raw),budget:current.nextCost};
        }
        if(reason!=='ready')debit(6.8);
      }else{
        const reward=act.kind==='offer'||act.kind==='skipOffer';
        const bundled=reward&&includedRewards>0;
        const cost=bundled?0:actionCost(ps,act);
        // The measured merge chain already includes two consecutive reward
        // selections. Unrelated and additional offers still consume time.
        includedRewards=bundled?includedRewards-1:cost===27?2:0;
        const part=act.kind==='equip'?ps.find(act.item)?.piece:
          act.kind==='sell'?ps.find(act.uid)?.piece:act.kind==='buy'?ps.shop.slots[act.idx]:null;
        current.actions.push({name:act.kind,cost,budget:estimate(ps,act),canEnd,at:left,bundled,id:part?.id,
          origin:ps.offers?.[0]?.source,offerCount:ps.offers?.length??0,
          picks:ps.offers?.[0]?.picks,slotCount:ps.hand.filter(p=>!p).length});
        debit(cost);
      }
      return index;
    },plan(m,ps,genState,genCheck,isBoss){
      assert.ok(current.exit&&m.round===current.round);
      current.layout='direct';
      if(current.exit==='ready')return;
      if([...ps.board.values()].some(p=>p.kind!=='chess')||!ps.board.size){
        current.layout='unsupported';return;
      }
      const packet=packetFor(m,ps,genState(m,ps,isBoss(m,ps)),left);
      const key=JSON.stringify(packet);
      const answer=globalThis.placements.get(key)??request(packet);
      globalThis.placements.set(key,answer);
      current.layout=answer.kind;
      current.requestedSteps=answer.info?.fullSteps??null;
      if(answer.reason)current.fallback=answer.reason;
      current.steps=executePlan(ps,answer,genCheck);
      debit(layoutSeconds(current.steps));
    }};
    const strategy={id:'offline-economy',base:ai.strategy,pickBand:()=>style.commander,
      *prepEnd(m,ps){
        assert.equal(current.round,m.round);
        const n=changes.length,before=policy.metrics().counters.layout;
        policy.layout(m,ps);
        current.extra=changes.length-n+policy.metrics().counters.layout-before;
        debit(layoutSeconds(current.extra));
        current.left=left;
        current.margin=fixed(left-current.reserve);
        const value=yield* ai.strategy.prepEnd(m,ps);
        current.ready=!!ps.ready;
        return value;
      }};
    const game=new Match({mode:'coop',roomCode:'OFFLINE',seed,modeId:mode,data,
      scheduler:new VirtualScheduler(),difficulty:rules.difficulty,
      seats:[0,1,2,3].map(seat=>({seat,playerId:'ai_'+seat,name:'Seat '+seat,isBot:true,connected:true})),
      botRehearsal:0,botStrategy:'legacy',botStrategySeats:{0:strategy},send:()=>true,broadcast(){},
      onEnd:v=>{end=v;},log:{info(){},warn(){},debug(){},error(...a){errors.push(a.join(' '));}}});
    try{
      const ps=game.order[0];ai.setup(game,ps);game.start();
      for(let i=0;i<500&&!game.order.every(p=>p.bandId);i++)assert.ok(game.sched.runNext());
      const opening={modeId:mode,stage:game.stageId,boss:game.bossId,bands:game.order.map(p=>p.bandId),
        disabled:[...game.disabledBonds],staticOff:rules.inactiveBondIds};
      assert.ok(game.order.every(p=>p.bandId)&&game.round<2&&!logs.length);
      const pool=new Set([...game.pool.entries.keys()].map(id=>game.gd.chess(id).name));
      if(ps.bandId!==style.commander||!required(style).every(b=>game.bondPlayable(b))||
          !style.core.every(n=>pool.has(n)))return null;
      assert.ok(await runMatch(game,()=>!!end));
      assert.deepEqual(errors,[]);
      const state=ai.stateOf(ps);
      assert.deepEqual(state.errs,[]);
      assert.ok(end&&end.modeId===mode&&end.players.length===4&&logs.length&&!game.errorCount&&state.rounds.every(r=>!r.fails));
      assert.equal(logs.length,rounds.length);
      const q=policy.metrics().first;
      const first=q?{round:q.r,name:q.name,kind:q.kind,x:q.x,score:rankScore(model,q.x)}:null;
      return {arm,opening,logs,win:!!end.victory,hidden:!!end.hiddenCleared,alive:!!ps.alive,life:ps.lp,
              target:ps.bonds[style.main]?.active?ps.bonds[style.main].layers??0:0,formed:rounds.at(-1).formed,
              first,changes,checks:guard.checks,rounds};
    }finally{game.dispose();}
  }
  return async({seed:first,opening})=>{
    for(let seed=first;seed<first+(opening?1:500);seed++){
      globalThis.placements=new Map();
      globalThis.arkMemo=inferenceMemo();
      const games={standard:await play(seed,'standard')};
      if(!games.standard)continue;
      if(opening)assert.deepEqual(games.standard.opening,opening);
      for(const arm of arms.slice(1)){
        games[arm]=await play(seed,arm);
        assert.deepEqual(games[arm].opening,games.standard.opening);
      }
      return {seed,style:styleId,games};
    }
    throw Error('no compatible opening in seed range '+first);
  };
}

export function verifyRow(row,req){
  if(req.opening)assert.equal(row.seed,req.seed);
  else assert.ok(Number.isSafeInteger(row.seed)&&row.seed>=req.seed&&row.seed<req.seed+500);
  assert.deepEqual(row.signature,signature);
  for(const arm of arms){
    const game=row.games[arm];
    assert.equal(game.arm,arm);
    assert.deepEqual(game.opening,req.opening??row.games.standard.opening);
    assert.equal(game.opening.modeId,modes[row.style][0]);
    assert.ok(game.logs.length>0&&game.logs.length===game.rounds.length);
    for(const [index,r] of game.logs.entries()){
      assert.equal(r.round,index+1);
      let left=fixed(r.limit-firstRead);
      let credit=0;
      for(const a of r.actions){
        const reward=['offer','skipOffer'].includes(a.name);
        assert.equal(a.bundled,reward&&credit>0);
        assert.equal(a.cost===0,a.bundled);
        credit=a.bundled?credit-1:a.cost===27?2:0;
        assert.equal(a.at,left);
        assert.ok(a.budget>=a.cost);
        if(a.canEnd)assert.ok(left>fixed(r.reserve+a.budget),'unsafe purchase '+JSON.stringify(a));
        left=fixed(left-a.cost);
      }
      assert.equal(left,r.beforeEnd);
      if(r.exit==='early'){
        assert.notEqual(arm,'standard');
        const w=windowFor(r.cap,r.reserve===26,r.nextCost);
        assert.ok(left>w.end&&left<=w.next&&r.cap===r.deployed);
      }
      if(r.exit!=='ready')left=fixed(left-6.8);
      else assert.ok(!r.steps&&!r.extra&&r.layout==='direct');
      if(r.steps)assert.ok(left>=fixed(r.reserve+layoutSeconds(r.steps)));
      left=fixed(left-layoutSeconds(r.steps)-layoutSeconds(r.extra));
      assert.equal(left,r.left);
      assert.equal(fixed(left-r.reserve),r.margin);
      if(arm!=='specialist')assert.ok(!r.extra&&!game.first&&!game.changes.length);
    }
  }
  return row;
}

export function totals(rows){
  const byArm=Object.fromEntries(arms.map(k=>[k,metrics(rows.map(r=>r.games[k]))]));
  return {signature,live:false,deviceInputs:0,otherSeats:'legacy',budget:'cold-estimate',
    note:'Local Match. No network or sensor overhead measurement. Estimated read and gesture times. No device-ready receipts.',
    seeds:rows.map(r=>r.seed),byArm};
}

async function run(style,count,workers,fresh){
  const {verifyModel}=await import('./squad-coop-probe.mjs');
  const model=verifyModel();
  const [mode,first,size]=modes[style];
  const selection=process.env.ECONOMY_REPLAY_SEEDS?.split(',').map(Number);
  const n=selection?selection.length:count||size;
  assert.ok(Number.isInteger(n)&&n>=1&&n<=size&&Number.isInteger(workers)&&workers>0&&workers<=6);
  if(fresh)assert.ok(!selection);
  const dir=join(runDir,fresh?'fresh':'replay',style);
  mkdirSync(dir,{recursive:true});
  console.log(dir);
  const rows=[],queue=[];
  for(let i=0;i<(selection?size:n);i++){
    const previous=fresh?{seed:first+100000+500*i,mode}:load(join(old,style+'-'+first,(first+500*i)+'.json'));
    if(selection&&!selection.includes(previous.seed))continue;
    assert.equal(previous.mode,mode);
    const request={seed:previous.seed,opening:previous.base?.opening};
    const file=join(dir,request.seed+'.json');
    if(existsSync(file))rows.push(verifyRow(load(file),request));
    else queue.push({request,file});
  }
  const seeds=[...rows.map(r=>r.seed),...queue.map(q=>q.request.seed)];
  assert.equal(new Set(seeds).size,n);
  checkHoldout(model,seeds,'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
  const all=[];
  try{
    await Promise.all(Array.from({length:Math.min(queue.length,workers)},()=>new Promise((resolve,reject)=>{
      const buffer=new SharedArrayBuffer(131072),len=new Int32Array(buffer,0,1);
      const worker=new Worker(new URL(import.meta.url),{workerData:{style,mode,buffer}});
      const child=spawn(join(source,'runtime/python.exe'),['-I','-B','-X','utf8',join(root,'tools/desktop_economy_replay.py')],
        {cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe'],env:{...process.env,
        SP_REPO:join(source,'engines/newsim-lifted'),ECON_VERSION:version,SH_TABLES:join(source,'engines/alpha-ark/engine/tables_v3_1_1.json'),
        OMP_NUM_THREADS:'1',OPENBLAS_NUM_THREADS:'1',MKL_NUM_THREADS:'1'}});
      const lines=createInterface({input:child.stdout});
      let pending,closed=false,error='';
      all.push(()=>{closed=true;lines.close();child.stdin.end();child.kill();return worker.terminate();});
      lines.on('line',line=>{
        if(Buffer.byteLength(line)>=buffer.byteLength-4)return reject(Error('oversized response'));
        const size=Buffer.from(buffer,4).write(line);
        Atomics.store(len,0,size);Atomics.notify(len,0);
      });
      child.stderr.on('data',s=>error=(error+s).slice(-2000));
      child.stdin.on('error',reject);child.on('error',reject);
      child.on('exit',code=>{if(!closed)reject(Error('placement worker exit '+code+' '+error));});
      worker.on('error',reject);
      worker.on('exit',code=>{if(!closed)reject(Error('simulation worker exit '+code));});
      worker.on('message',msg=>{
        try{
          if(msg.packet){child.stdin.write(JSON.stringify(msg.packet)+'\n');return;}
          if(msg!=='ready'){
            const row=verifyRow({signature,...msg},pending.request);
            writeFileSync(pending.file,JSON.stringify(row)+'\n',{flag:'wx'});
            rows.push(row);
            console.log(rows.length+'/'+n,row.seed,arms.map(k=>[row.games[k].target,row.games[k].logs.filter(r=>r.exit==='early').length]));
          }
          pending=queue.shift();
          if(!pending)resolve();else worker.postMessage(pending.request);
        }catch(error){reject(error);}
      });
    })));
    assert.equal(rows.length,n);
    assert.equal(new Set(rows.map(r=>r.seed)).size,n);
    checkHoldout(model,rows.map(r=>r.seed),'relay-sequence-v1',{cap:999,highAbove:500,lowBelow:200});
    const output=totals(rows.sort((a,b)=>a.seed-b.seed));
    writeFileSync(join(dir,(selection?'subset-':'summary-')+n+'.json'),JSON.stringify(output,null,2)+'\n');
    console.log(output.byArm);
  }finally{await Promise.all(all.map(fn=>fn()));}
}
if(!isMainThread){
  const evaluate=await setup(workerData.style,workerData.mode,workerData.buffer);
  parentPort.on('message',async q=>parentPort.postMessage(await evaluate(q)));
  parentPort.postMessage('ready');
}else if(process.argv[1]===fileURLToPath(import.meta.url)){
  const [s,n='0',w='2',batch='replay']=process.argv.slice(2);
  assert.ok(['replay','fresh'].includes(batch));
  await run(s,Number(n),Number(w),batch==='fresh');
}
