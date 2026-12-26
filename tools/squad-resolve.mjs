// Run immediately after a held-out evaluation, before changing its sources.
import {readFileSync,writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {pool} from '../lib/squad-pool.mjs';
import {audit,squadIndex} from '../lib/squad-audit.mjs';

const [rawIndex,phase='valid']=process.argv.slice(2);
const index=squadIndex(rawIndex);
assert.ok(['valid','test'].includes(phase));
const root=fileURLToPath(new URL('../',import.meta.url));
const dir=join(root,'runs/desktop-lab/squad-'+index);
const hash=f=>createHash('sha256').update(readFileSync(f)).digest('hex');
const read=f=>JSON.parse(readFileSync(f,'utf8'));
const plan=read(join(dir,phase+'.json')),report=audit(dir,phase);
for(const [k,v] of Object.entries(plan.sources))assert.equal(hash(join(root,k)),v,k);
const styles=read(join(root,'client/data/styles.json')).filter(s=>['court','leithanien'].includes(s.id));
const jobs=[],rows=[];
const path=key=>join(dir,'rows',key+'.json');
for(const style of styles)for(let i=0;i<plan.n;i++){
  const key=phase+'-'+style.id+'-'+i;
  const {seed,out}=read(path(key));
  const pieces=out.full.first?.command.own.pieces;
  if(pieces?.some(p=>p.kind==='chess'&&p.id.includes('_diy')&&!p.resolved))
    jobs.push({style,phase,key,first:seed,variants:['full']});
}
await pool(jobs,{workers:4,policy:'squad-trace'},v=>{
  const old=read(path(v.key)),first=v.out.full.first,without=structuredClone(v.out.full);
  assert.equal(v.seed,old.seed);
  for(const p of without.first.command.own.pieces)delete p.resolved;
  assert.deepEqual(JSON.parse(JSON.stringify(without)),old.out.full,'重放与首轮不符 '+v.key);
  rows.push({key:v.key,seed:v.seed,originalSha256:hash(path(v.key)),first});
});
assert.equal(rows.length,jobs.length);
rows.sort((a,b)=>a.key.localeCompare(b.key));
writeFileSync(join(dir,phase+'-resolved.json'),JSON.stringify({modelSha256:report.modelSha256,rows})+'\n');
console.log({replayed:rows.length,originalsChanged:false});
