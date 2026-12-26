import assert from 'node:assert/strict';
import { Worker, workerData, parentPort } from 'node:worker_threads';
import { startPlacement, installedModels } from './models.mjs';
import { version } from './study.mjs';

export const goal = {total:1000,kinds:5,floor:50};
export const config = {level:20,target:'total'};

// The pinned adapter has no public scoring callback. Add it in memory only in
// this worker, before any action is submitted to the unmodified Match engine.
export async function playBatch(run) {
  const { registerHooks } = await import('node:module');
  if (!registerHooks) throw Error('需要 Node 22.15+ 或 24');
  const { simulate } = await import('./sim.mjs');
  const adapter = new URL('../.runtime/alpha/training/demo/upeval_ai.mjs',import.meta.url).href;
  const accelerate=workerData.fast?(await import('./seven-linear.mjs')).accelerateLinear:null;
  const memo=workerData.options?.branchCache?(await import('./seven-cache.mjs')):null;
  const gpu=workerData.options?.brickGpu;
  if(gpu){
    assert.ok(workerData.options.brick&&workerData.fast&&memo,'CUDA 经济推理仅用于积木训练采样');
    const {createForward}=await import('./brick-econ-client.mjs');
    const id=workerData.workerIndex;
    const forward=createForward(gpu.buffers[id],gpu.signal,id);
    globalThis.arkEcon=(cpu,...args)=>forward(cpu,...args);
    globalThis.arkEcon.stats=forward.stats;
  }
  const anchor = 'v = value; p = e[a] / z;';
  let choose, calls, layout;
  globalThis.arkReservePick = (...args) => {calls++;return choose(...args);};
  globalThis.arkCourtLayout = (...args) => layout?.(...args);
  const hook=registerHooks({
    load(path,context,next) {
      const result=next(path,context);
      if (path!==adapter) return accelerate?accelerate(path,result):result;
      let code=Buffer.from(result.source).toString('utf8');
      if(memo)code=memo.withMemo(code);
      if(gpu){
        // Core choice, DIY and card selection stay on the reference path.
        const call='const { logits, value } = globalThis.arkMemo.forward(A.forward,';
        assert.equal(code.split(call).length,2);
        code=code.replace(call,
          "const infer=(phase==='econ'||phase==='offer')?globalThis.arkEcon.bind(null,A.forward):A.forward; "+
          "const { logits, value } = globalThis.arkMemo.forward(infer,");
      }
      if(workerData.options?.court) {
        for(const [where,at] of [['before','if (GEN_PORTS.length) {'],['after','rec.board = C.boardChess(ps)']]){
          assert.equal(code.split(at).length,2,'布阵适配器版本不匹配');
          code=code.replace(at,`globalThis.arkCourtLayout('${where}',m,ps); `+at);
        }
      }
      assert.equal(code.split(anchor).length,2,'AlphaArk 适配器版本不匹配');
      const phases=workerData.options?.includeOffers ? "phase === 'econ' || phase === 'offer'" : "phase === 'econ'";
      const exact=gpu?'globalThis.arkExactScores=()=>A.forward(NET,tk.ti,tk.tf,tk.ptr,cands,tk.tp).logits; ':'';
      return {...result,source:code.replace(anchor,
        "if ("+phases+") { "+exact+"a = globalThis.arkReservePick(m,ps,cands,logits,a); } "+anchor)};
    }
  });
  // Optional shared counter for runs where work can migrate between workers.
  // Legacy probes keep their fixed worker-to-variant assignment.
  const queue=workerData.queue&&new Int32Array(workerData.queue);
  let local=0;
  try {
    for (;;) {
      const index=queue?Atomics.add(queue,0,1):local++;
      if(index>=workerData.seeds.length)break;
      const job=workerData.seeds[index];
      const seed=workerData.options?.seven?job.seed:job;
      assert.ok(Number.isSafeInteger(seed),'模拟种子无效');
      if(memo)globalThis.arkMemo=memo.inferenceMemo();
      if(gpu)for(const k of Object.keys(globalThis.arkEcon.stats))globalThis.arkEcon.stats[k]=0;
      const play = async (phase,policy,onLayout) => {
        choose=policy;
        layout=onLayout;
        calls=0;
        const row=await simulate(config,{id:'alpha_full',seed,phase});
        assert.ok(calls>0,'未获取经济决策');
        assert.equal(row.modelStats.actionFailures,0,'动作执行失败');
        assert.equal(row.modelStats.placementFallbacks.length,0,'站位回退');
        return row;
      };
      const outcome=await run(job,play,workerData.options);
      if(memo)outcome.cache=globalThis.arkMemo.stats;
      if(gpu)outcome.gpu={...globalThis.arkEcon.stats};
      parentPort.postMessage(queue?{index,outcome}:outcome);
    }
    parentPort.postMessage('done');
  } finally {
    hook.deregister();
    delete globalThis.arkReservePick;
    delete globalThis.arkCourtLayout;
    delete globalThis.arkMemo;
    delete globalThis.arkEcon;
    delete globalThis.arkExactScores;
  }
}

export async function runBatch(entry,seeds,workers,onPair,options={}) {
  if (!installedModels().includes('alpha_full')) throw Error('请安装 AlphaArk 模型');
  const service=startPlacement(), pool=[];
  try {
    const placementPort=await service.ready;
    await Promise.all(Array.from({length:Math.min(workers,seeds.length)},(_,i)=>new Promise((resolve,reject)=>{
      const batch=seeds.filter((_,j)=>j%workers===i);
      const w=new Worker(new URL(entry),{workerData:{version,placementPort,seeds:batch,options,workerIndex:i}});
      pool.push(w);
      let done=false,timer;
      function reset(){
        clearTimeout(timer);
        timer=setTimeout(()=>reject(Error('成对模拟超时')),180000);
        timer.unref();
      }
      reset();
      w.on('error',reject);
      w.on('exit',()=>{clearTimeout(timer);if(!done)reject(Error('模拟提前停止'));});
      w.on('message',pair=>{
        reset();
        if(pair==='done'){done=true;resolve();return;}
        try {onPair(pair);} catch(e) {reject(e);}
      });
    })));
  } finally {
    await Promise.all(pool.map(w=>w.terminate()));
    service.close();
  }
}
