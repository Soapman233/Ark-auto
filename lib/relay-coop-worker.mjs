import {parentPort,workerData} from 'node:worker_threads';
import {coop} from './relay-coop.mjs';
const simulate=await coop(workerData.gpu);
parentPort.on('message',async ({phase,style,slot,first})=>{
  for(let seed=first;seed<first+300;seed++){
    const out=await simulate(style,seed,workerData.model);
    if(!out)continue;
    parentPort.postMessage({phase,id:style.id,slot,seed,out,games:out.full.first?2:1});
    return;
  }
  throw Error('没有可入池开局 '+style.id+' '+first);
});
parentPort.postMessage('ready');
