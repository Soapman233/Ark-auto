// Run the shipped placement and scorer on the adapter's observable features.
// The synchronous Match runs on a worker. Its parent owns one Python process
// per worker and never supplies a seed or future wave to the layout process.
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {registerHooks} from 'node:module';
import {parentPort} from 'node:worker_threads';
import assert from 'node:assert/strict';
import {simulator} from './native-style-sim.mjs';
import {version} from './study.mjs';

const kit=fileURLToPath(new URL('../.runtime/ark-full/ArkHarness',import.meta.url));
const source=kit+'/engines/alpha-ark';
export function placementHost(){
  const buffer=new SharedArrayBuffer(65536),length=new Int32Array(buffer,0,1);
  const child=spawn(kit+'/runtime/python.exe',['-I','-B','-X','utf8',kit+'/harness/adapters/alpha_layout.py',
    source,kit+'/models/alpha-ark'],{windowsHide:true,stdio:['pipe','pipe','pipe'],env:{...process.env,
      SP_REPO:kit+'/engines/newsim-lifted',ECON_VERSION:version,SH_TABLES:source+'/engine/tables_v3_1_1.json'}});
  const lines=createInterface({input:child.stdout});
  let error='',closed=false;
  function respond(line){
    const size=Buffer.from(buffer,4).write(line);
    Atomics.store(length,0,size);Atomics.notify(length,0);
  }
  lines.on('line',respond);
  child.stderr.on('data',s=>error=(error+s).slice(-800));
  const fail=e=>{if(!closed){error+=e;closed=true;respond(JSON.stringify({error}));}};
  child.on('error',fail);child.stdin.on('error',fail);child.on('exit',code=>fail('worker exit '+code));
  return {buffer,post:line=>{
    if(closed)throw Error(error);
    child.stdin.write(line+'\n');
  },close(){closed=true;lines.close();child.stdin.end();child.kill();}};
}

export async function nativeSimulator(experiment,buffer){
  const len=new Int32Array(buffer,0,1);
  const stats={layouts:0,restored:0,calls:0};
  function run(_,line){
    stats.calls++;
    Atomics.store(len,0,0);
    parentPort.postMessage({placement:line});
    if(Atomics.wait(len,0,0,30000)==='timed-out')throw Error('桌面布阵超时');
    const reply=Buffer.from(buffer,4,Atomics.load(len,0)).toString();
    const data=JSON.parse(reply);
    if(!data.plan)throw Error('桌面布阵异常 '+reply.slice(-350));
    return reply;
  }
  globalThis.arkNativePlan=(m,ps,isBoss,genState,genCheck,applyPlan)=>{
    if(!m.wave&&!isBoss(m,ps))return;
    const state=genState(m,ps,isBoss(m,ps));
    const start=state.pieces.filter(p=>p.at).map(p=>[p.uid,p.at,p.d]);
    const result=JSON.parse(globalThis.arkMemo.place(run,0,JSON.stringify(state)));
    stats.layouts++;
    if(genCheck(ps,result.plan)||!applyPlan(ps,result.plan)){
      stats.restored++;
      assert.ok(applyPlan(ps,start),'无法恢复布阵');
    }
  };
  const adapter=new URL('../.runtime/alpha/training/demo/upeval_ai.mjs',import.meta.url).href;
  const anchor='C.placeLinks(m, ps, frontOf);';
  const hook=registerHooks({load(path,ctx,next){
    const r=next(path,ctx);
    if(path!==adapter)return r;
    const code=Buffer.from(r.source).toString();
    assert.equal(code.split(anchor).length,2);
    return {...r,source:code.replace(anchor,anchor+' globalThis.arkNativePlan(m,ps,isBoss,genState,genCheck,applyPlan);')};
  }});
  try{return {...await simulator(experiment),stats};}finally{hook.deregister();}
}
