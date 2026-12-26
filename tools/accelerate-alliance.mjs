// Optional low-priority backfill for the fixed 16/8 run. Production jobs
// count upwards. Helpers work in reverse with an untouched gap for the two
// foreground writers. Every result must match the original worker fingerprint.
import {constants,setPriority,freemem} from 'node:os';
import {readFileSync,existsSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {Worker} from 'node:worker_threads';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {ids} from './desktop_alliance.mjs';
import {setTimeout as sleep} from 'node:timers/promises';
const root=new URL('../',import.meta.url);
const mode='mode_multi_abyss',band='band_bonus',folder='runs/desktop-lab/alliance-13/'+mode+'-'+band+'/';
const file=n=>new URL(folder+n+'.json',root);
const hash=v=>createHash('sha256').update(v).digest('hex');
const digest=p=>hash(readFileSync(new URL(p,root)));
const probe=hash(['tools/train-alliance.mjs','tools/desktop_alliance.mjs',
  'tools/desktop_squad_rules.mjs','client/data/styles.json','lib/relay-coop.mjs','lib/desktop-onnx.mjs',
  'lib/court-layout.mjs','.runtime/ark-full/ArkHarness/bridge/screen.mjs'].map(digest).join(''));
assert.equal(probe,JSON.parse(readFileSync(file(446000000))).probe);
setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
const extra=Number(process.argv[2]||4);
assert.ok(Number.isSafeInteger(extra)&&extra>0&&extra<=6);
const lanes=[{base:446000000,split:'train',next:16*13-1},{base:449000000,split:'valid',next:8*13-1}];
function remaining(lane){
  while(lane.next>=0&&existsSync(file(lane.base+500*lane.next)))lane.next--;
  let gap=0;
  for(let i=lane.next;i>=0&&!existsSync(file(lane.base+500*i));i--)gap++;
  return gap;
}
function next(){
  const lane=lanes.map(l=>[remaining(l),l]).sort((a,b)=>b[0]-a[0])[0];
  if(lane[0]<extra+7)return;
  const l=lane[1],n=l.next--;
  return {start:l.base+n*500,style:ids[n%13],split:l.split};
}
let done=0;
async function worker(i){
  await sleep(i*1250);
  while(freemem()<2400*1024**2){
    if(lanes.every(l=>remaining(l)<extra+7))return;
    await sleep(15000);
  }
  const host=placementHost();
  const w=new Worker(new URL('train-alliance.mjs',import.meta.url),{workerData:{mode,band,buffer:host.buffer}});
  let job;
  try{
    await new Promise((resolve,reject)=>{
      w.on('error',reject);
      w.on('message',msg=>{
        try{
          if(msg.placement)return host.post(msg.placement);
          if(msg!=='ready'){
            assert.equal(msg.start,job.start);
            const data=JSON.stringify({probe,...msg})+'\n',dest=file(msg.start);
            if(existsSync(dest))assert.equal(readFileSync(dest,'utf8'),data);
            else writeFileSync(dest,data,{flag:'wx'});
            if(++done%10===0)console.log(done,'completed',lanes.map(remaining),'remaining',Math.round(process.uptime()),'s');
          }
          if(freemem()<1600*1024**2)return resolve();
          job=next();
          if(job)w.postMessage(job);else resolve();
        }catch(e){reject(e);}
      });
    });
  }finally{await w.terminate();host.close();}
}
await Promise.all(Array.from({length:extra},(_,i)=>worker(i)));
console.log('backfill',done);
