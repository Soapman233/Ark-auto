import assert from 'node:assert/strict';
import {get,run} from '../lib/ten-archive.mjs';
import {later} from '../lib/ten-choice.mjs';
const jobs=get('selection').jobs.map(j=>({...j,extended:true,plans:['base',...later]}));
await run('extended',jobs);
for(const j of jobs){
  const q=get('extended/'+j.seed).results.base,ref=get('sample/'+j.seed).results.base;
  for(const p of later)delete q.points.ten[p];
  assert.deepEqual(q,ref,'扩展采样基线不一致 '+j.seed);
}
console.log('identical',jobs.length);