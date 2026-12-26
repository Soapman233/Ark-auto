// Same-seed diagnosis for the selected Sargon style. Retain every run,
// including regressions. These are reused diagnostic seeds, not a new test set.
import assert from 'node:assert/strict';
import {Worker,isMainThread,workerData} from 'node:worker_threads';
import {readFileSync,writeFileSync} from 'node:fs';
import {registerHooks} from 'node:module';
import {setPriority,constants} from 'node:os';
import {placementHost} from '../lib/desktop-onnx.mjs';
import {createHash} from 'node:crypto';
const sequence=new URL('probe-alliance-sequence.mjs',import.meta.url);
const folder=new URL('../runs/desktop-lab/alliance-13/sequence/',import.meta.url);
const read=name=>JSON.parse(readFileSync(new URL(name,folder)));
if(!isMainThread){
  registerHooks({load(url,ctx,next){
    const result=next(url,ctx);
    if(url!==sequence.href)return result;
    const code=Buffer.from(result.source).toString();
    assert.equal(code.split('changes<4').length,2);
    assert.ok([1,2,3].includes(workerData.limit));
    return {...result,source:code.replace('changes<4','changes<'+workerData.limit)};
  }});
  await import(sequence);
}else{
  setPriority(0,constants.priority.PRIORITY_BELOW_NORMAL);
  const header=read('result-4.json');
  assert.equal(createHash('sha256').update(readFileSync(sequence)).digest('hex'),header.probe);
  const files=Array.from({length:4},(_,i)=>read((490001500+6500*i)+'.json'));
  const output=files.map(r=>{
    assert.ok(r.style==='sargon'&&r.opening.bands[0]==='band_sargon'&&r.probe===header.probe);
    return {seed:r.seed,changes:r.trials.filter(t=>t.take),results:[r.base]};
  });
  async function execute(limit){
    const host=placementHost();
    const w=new Worker(new URL(import.meta.url),{workerData:{mode:header.mode,band:'native',limit,buffer:host.buffer}});
    try{
      await new Promise((resolve,reject)=>{
        let index=-1;
        const send=()=>{
          do{index++;}while(index<files.length&&output[index].changes.length<=limit);
          if(index>=files.length)return resolve();
          const r=files[index];
          w.postMessage({style:r.style,start:r.seed,split:'prefix'});
        };
        w.on('error',reject);
        w.on('message',data=>{
          try{
            if(data.placement)return host.post(data.placement);
            if(data==='ready')return send();
            const r=files[index];
            assert.equal(data.seed,r.seed);
            assert.deepEqual(data.opening,r.opening);
            assert.deepEqual(data.base,r.base);
            assert.deepEqual(data.trials.filter(t=>t.take),output[index].changes.slice(0,limit));
            output[index].results[limit]=data.guided;
            console.log(r.seed,limit,data.guided.win,data.guided.hidden,data.guided.target);
            send();
          }catch(e){reject(e);}
        });
      });
    }finally{await w.terminate();host.close();}
  }
  await Promise.all([1,2,3].map(execute));
  for(const [i,row] of output.entries()){
    row.results[row.changes.length]=files[i].guided;
    assert.ok(Array.from(row.results).every(v=>v&&v.decisions>0));
  }
  writeFileSync(new URL('sargon-prefix.json',folder),JSON.stringify({diagnostic:true,deviceInputs:0,
    modelId:header.modelId,description:'Result at index k uses at most k accepted changes from the same seed.',rows:output},null,2)+'\n');
}
