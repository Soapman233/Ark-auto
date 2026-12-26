import { existsSync, readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { version } from './study.mjs';

const local = path => fileURLToPath(new URL(path,import.meta.url));
const engine=local('../.runtime/engine');
const root=local('../.runtime/alpha');
const net = root+'/econ-v0.3.1';
const desktopNet = local('../.runtime/ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0');
const api = '../.runtime/alpha/training/demo/upeval_ai.mjs';

export function placementSettings(env=process.env){
  const device=env.ARK_PLACEMENT_DEVICE??'cpu';
  const value=env.ARK_PLACEMENT_BATCH??'1';
  if(!['cpu','cuda'].includes(device))throw Error('ARK_PLACEMENT_DEVICE 仅支持 cpu 或 cuda');
  if(!/^[1-9]\d?$/.test(value)||Number(value)>32)throw Error('ARK_PLACEMENT_BATCH 必须为 1 至 32 的整数');
  const venv=device==='cuda'?'training-cuda':'placement-env';
  const python=local('../.runtime/'+venv+'/'+(process.platform==='win32'?'Scripts/python.exe':'bin/python'));
  return {device,batch:Number(value),python,timeoutMs:device==='cuda'?180000:90000};
}

export function installedModels(){
  if(![net,net+'.json',local(api)].every(existsSync)) return [];
  return existsSync(placementSettings().python) && existsSync(root+'/placement-v0.2.0.pt') ? ['alpha_econ','alpha_full'] : ['alpha_econ'];
}

export function startPlacement(){
  const {device,batch,python,timeoutMs}=placementSettings();
  if(!existsSync(python))throw Error('缺少 '+device+' 站位环境 '+python);
  const child=spawn(python,['-B','-u','-X','utf8',local('placement.py'),'--dev',device,'--max-batch',String(batch)],
    {windowsHide:true,stdio:['pipe','pipe','pipe']});
  let log='';
  const ready=new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>{
      child.kill();
      reject(Error(device+' 站位服务启动超时'));
    },timeoutMs);
    child.on('error',e=>{clearTimeout(timeout);reject(e);});
    child.on('exit',code=>{
      clearTimeout(timeout);
      reject(Error('站位服务启动失败 ('+code+') '+log.slice(-1100)));
    });
    child.stderr.on('data',text=>{log=(log+text).slice(-2000);});
    let out='';
    child.stdout.on('data',text=>{
      out=(out+text).slice(-2000);
      const match=/ARK_PORT (\d+)\r?\n/.exec(out);
      if(match){clearTimeout(timeout);resolve(Number(match[1]));}
    });
  });
  return {ready,device,batch,close(){child.stdin.end();child.kill();}};
}

// Loaded only inside the simulation worker. The upstream adapter reads these switches at import time.
const adapters = new Map();
export async function alpha(id,data,port,modeId){
  if(modeId!=='mode_single_20' && modeId!=='mode_single_15') throw Error('模型不支持该规程');
  if(adapters.size && process.env.ECON_MODE!==modeId) throw Error('切换规程需使用独立模拟线程');
  if(id==='alpha_full' && !port) throw Error('站位服务不可用，未回退');
  if(adapters.has(id)) return adapters.get(id);
  const [weights,hash]=id==='desktop_econ'
    ? [desktopNet,'ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131']
    : [net,'bb2f8abaf42d01757da0d2415dad76da78fa77188a2cc0dfcc4f9372c853b82d'];
  for(const [path,digest] of [[weights,hash],
      [weights+'.json','b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6']]){
    if(createHash('sha256').update(readFileSync(path)).digest('hex')!==digest) throw Error('经济模型校验失败');
  }
  for(const key of Object.keys(process.env)){
    if(/^(ECON_|SH_|UPEVAL_)/.test(key)) delete process.env[key];
  }
  Object.assign(process.env,{
    ECON_VERSION:version, ECON_MODE:modeId, SP_REPO:engine, ECON_MORPHFEAT:'1',
    ECON_DIY:'1', ECON_DIY_POOL:root+'/data/pool/diy_pool.json', ECON_DIY_TIERS:'5',
    ECON_POTENTIAL:'1', ECON_CULTIVATE:'6=3,*=0', ECON_NO_ITEM_SELL:'1', ECON_OFFER_WAIT:'1',
    SH_ITEM_ROW:'1', ECON_ITEM_DESTROY:'0', ECON_OFFER_FEAT:'1', ECON_MERGE_FEAT:'1', SH_MAP_FEAT:'1',
  });
  const {makeAI}=await import(api);
  const ai=await makeAI({REPO:engine,data,cfg:{
    net:weights, genPorts:id==='alpha_full'?[port]:[], genMode:'b', coreChoice:'model',
    potential:1, cultivate:{6:3,'*':0}, autosell:false, logSteps:false,
  }});
  adapters.set(id,ai);
  return ai;
}
