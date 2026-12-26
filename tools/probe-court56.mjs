// Single offline rollout worker and one serialized ONNX placement host.
import {readFileSync as read,mkdirSync,writeFileSync,existsSync} from 'node:fs';
import {registerHooks} from 'node:module';
import {Worker,isMainThread,workerData} from 'node:worker_threads';
import {setPriority,constants} from 'node:os';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {inspectCourt,arrangeCourt} from '../lib/court-layout.mjs';
const path=p=>new URL('../'+p,import.meta.url), get=p=>JSON.parse(read(p));
const hash=b=>createHash('sha256').update(b).digest('hex');
const files=['tools/train-alliance.mjs','tools/desktop_alliance.mjs','tools/desktop_squad_rules.mjs','client/data/styles.json',
  'lib/relay-coop.mjs','lib/desktop-onnx.mjs','lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'];
const probe=hash(files.map(x=>hash(read(path(x)))).join(''));
assert.equal(probe,get(path('client/data/alliance-13.json')).probe);
const net=['ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0','upstream/alpha-ark-v0.3.2/econ-v0.3.2'];
const digest=['ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131','2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c'];
for(let i=0;i<2;i++)assert.equal(hash(read(path('.runtime/'+net[i]))),digest[i]);
const active=(ps,id)=>ps.bonds[id]?.active||false;
function instrument(style,agent){
  const turns=[],snapshots=[],memory={};
  const chess=p=>p?.kind==='chess';
  function pick(ps,round,cs,logits,index,left,reserve,stop,sold,benched,step){
    const name=p=>chess(p)?ps.gd.chess(p.id).name:null;
    const ref=a=>a.kind==='buy'?ps.shop.slots[a.idx]:a.kind==='offer'?ps.offers[0]?.slots[a.idx]:a.uid!=null?ps.find(a.uid)?.piece:null;
    const list=cs.map(({act:a},k)=>({a,k,p:ref(a),n:name(ref(a)),logit:logits[k]}));
    const offer=list[index].a.kind==='offer';
    const visible=offer?ps.offers[0].slots:ps.shop.slots;
    const board=[...ps.board.values()].filter(chess),hand=ps.hand.filter(chess);
    const held=board.concat(hand).map(name);
    const core=n=>style.core.includes(n);
    const original=list[index];
    const choice=agent?agent.pick({ps,round,left,reserve,stop,sold,benched,list,index,offer,board,hand,held,original,name,core,memory}):null;
    const picked=list[choice?.index??index];
    assert.ok(picked);
    if(picked!==original)assert.ok(stop===null&&left>=reserve+7);
    const event={round,step,left:+left.toFixed(3),reserve,cutoff:stop!==null,lp:ps.lp,funds:ps.funds,level:ps.shop.level,
      hand:hand.map(name).filter(core),on:board.map(name).filter(core),count:ps.deployCount,cap:ps.deployCap,
      phase:offer?'offer':'shop',seen:visible.filter(p=>chess(p)&&!p.sold&&core(name(p))).map(name),
      candidates:list.filter(x=>['buy','offer'].includes(x.a.kind)&&core(x.n)).map(x=>x.n),
      original:[original.a.kind,original.n],chosen:[picked.a.kind,picked.n],reason:choice?.reason};
    turns.push(event);
    return picked.k;
  }
  function layout(ps,r,left,reserve){
    const names=arr=>[...arr].filter(chess).map(p=>ps.gd.chess(p.id).name);
    const board=names(ps.board.values()),hand=names(ps.hand);
    const details=style.core.map(n=>[n,board.includes(n),hand.includes(n)]);
    const plan=details.every(([,on])=>on)?arrangeCourt(ps,false,'凛御银灰'):null;
    const moves=agent?.layout?.({ps,r,left,reserve,plan,arrangeCourt,memory})||[];
    snapshots.push({r,board,hand,lp:ps.lp,funds:ps.funds,left,reserve,level:ps.shop.level,details,plan,moves,
      layout:inspectCourt(ps),active:active(ps,style.main),layers:ps.bonds[style.main]?.layers||0});
  }
  return {turns,snapshots,pick,layout};
}
if(!isMainThread){
  const {agentPath,netId}=workerData,agent=agentPath?await import(agentPath):null;
  globalThis.monitorCourt=s=>instrument(s,agent);
  const src=path(files[0]);
  registerHooks({load(url,ctx,next){
    const r=next(url,ctx);
    if(url!==src.href&&url!==path('lib/relay-coop.mjs?offline-squad').href)return r;
    let code=Buffer.from(r.source).toString();
    const edit=(a,b)=>{assert.equal(code.split(a).length,2,a);code=code.replace(a,b);};
    if(url===src.href){
      edit('const rounds=[],errors=[]','const tracer=globalThis.monitorCourt(s),rounds=[],errors=[]');
      edit('if(!first&&i===best&&stop===null)','if(false)');
      edit('const a=cands[i].act;', 'i=tracer.pick(ps,r,cands,logits,i,left,cfg.isBoss?26:12,stop,sold,benched,decisions);const a=cands[i].act;');
      edit('yield* ai.strategy.prepEnd(m,ps);','yield* ai.strategy.prepEnd(m,ps);tracer.layout(ps,m.round,left,rules.rounds[m.round].isBoss?26:12);');
      edit('return {opening,first,result:{','return {opening,rounds,snapshots:tracer.snapshots,turns:tracer.turns,result:{');
      edit('let test=null;', 'return {seed,...base};let test=null;');
    }else if(netId){edit(net[0],net[1]);edit(digest[0],digest[1]);}
    return {...r,source:code};
  }});
  await import(src);
}else{
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  Object.assign(process.env,{OMP_NUM_THREADS:'1',OPENBLAS_NUM_THREADS:'1',MKL_NUM_THREADS:'1',OMP_WAIT_POLICY:'PASSIVE'});
  const [variant='scan',count='8',origin='449000000',policy='both']=process.argv.slice(2);
  assert.ok(/^[a-z0-9]+$/.test(variant)&&/^\d+$/.test(origin)&&+count>0&&+count<=64&&Number.isInteger(+count));
  const agentPath=variant==='scan'?null:path('tools/probe-court56-'+variant+'.mjs');
  const version=hash(hash(read(new URL(import.meta.url)))+(agentPath?hash(read(agentPath)):''));
  for(const netId of policy==='both'?[0,1]:[+policy]){
    assert.ok([0,1].includes(netId));
    const dir=path('runs/desktop/assessment056/court/'+variant+'-'+version.slice(0,10)+'/'+(netId?'032':'030')+'/');
    mkdirSync(dir,{recursive:true});
    const host=placementHost(),worker=new Worker(new URL(import.meta.url),{workerData:{mode:'mode_multi_abyss',band:'band_bonus',netId,buffer:host.buffer,agentPath:agentPath?.href}});
    let i=0,job;
    try{
      await new Promise((resolve,reject)=>{
        const more=()=>{
          while(i<+count){
            const start=+origin+i++*6500,file=new URL(start+'.json',dir);
            const archived=+origin===449000000&&i<=8;
            const row=archived?get(path('runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus/'+start+'.json')):null;
            const previous=archived?(netId?get(path('runs/desktop/assessment054/alpha032/styles/'+start+'.json')).result:row.base):null;
            job={start,file,row,previous};
            if(existsSync(file)){assert.equal(get(file).version,version);continue;}
            return worker.postMessage({style:'court',start:row?.seed??start,split:'valid'});
          }
          resolve();
        };
        worker.on('error',reject);
        worker.on('message',m=>{
          try{
            if(m==='ready')return more();
            if(m.placement)return host.post(m.placement);
            if(job.row){
              assert.equal(m.seed,job.row.seed);
              assert.deepEqual(m.opening,job.row.opening);
              if(!agentPath)assert.deepEqual(m.result,job.previous);
            }
            assert.equal(m.rounds.length,m.snapshots.length);
            assert.equal(m.turns.length,m.result.decisions);
            const changed=m.turns.filter(t=>t.reason).length;
            const row={offline:true,verifiedLive:false,deviceInputs:0,variant,version,probe,model:digest[netId],start:job.start,...m};
            writeFileSync(job.file,JSON.stringify(row)+'\n',{flag:'wx'});
            console.log(variant,netId,i,m.seed,m.result.win,m.result.hidden,m.result.formed,Math.max(...m.rounds.map(r=>r.cores)),changed,Math.round(process.uptime()));
            more();
          }catch(e){reject(e)}
        });
      });
    }finally{await worker.terminate();host.close();}
    console.log(dir.href);
  }
}
