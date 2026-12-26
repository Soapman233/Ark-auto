import assert from 'node:assert/strict';
import {get,run,verify} from '../lib/nine-archive.mjs';
const jobs=get('sample/config').jobs.filter(j=>j.only==='open'&&get('sample/'+j.seed).results.base.points.nine.open)
  .map(j=>({...j,plans:['base','core']}));
await run('core',jobs);
for(const j of jobs){
  const q=get('core/'+j.seed);
  verify(j,q,null);
  assert.deepEqual(q.results.base,get('sample/'+j.seed).results.base);
}
console.log('early replays',jobs.length);