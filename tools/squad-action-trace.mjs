// Instrument only already audited trajectories and compare every outcome.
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
  if(out.learned.changes.length)jobs.push({style,phase,key,first:seed,variants:['learned']});
}
assert.equal(jobs.length,report.overall.learned.changed);
const model=read(join(dir,'model.json'));
const options={workers:6,policy:'squad-action-trace',model,planDigest:plan.sources['lib/squad-plan.mjs']};
await pool(jobs,options,v=>{
  const old=read(path(v.key)),{timeline:commands,...replayed}=JSON.parse(JSON.stringify(v.out.learned));
  assert.equal(v.seed,old.seed);
  assert.deepEqual(replayed,old.out.learned,'重放结果与原记录不符 '+v.key);
  const project=({r,kind,name,step})=>({r,kind,name,step});
  assert.deepEqual(commands.map(project),replayed.changes.filter(c=>!c.afterClear).map(project));
  assert.deepEqual(commands[0].command,replayed.first.command);
  rows.push({key:v.key,seed:v.seed,originalSha256:hash(path(v.key)),commands});
});
assert.equal(rows.length,jobs.length);
rows.sort((a,b)=>a.key.localeCompare(b.key));
writeFileSync(join(dir,phase+'-trace.json'),JSON.stringify({modelSha256:report.modelSha256,rows})+'\n');
console.log({trajectories:rows.length,proposals:rows.reduce((n,r)=>n+r.commands.length,0)});
