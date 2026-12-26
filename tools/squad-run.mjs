import {existsSync,readFileSync,writeFileSync,mkdirSync,renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import assert from 'node:assert/strict';
import {pool} from '../lib/squad-pool.mjs';

const base=fileURLToPath(new URL('../',import.meta.url));
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const hash=file=>createHash('sha256').update(readFileSync(file)).digest('hex');
const catalog=read(join(base,'client/data/styles.json')).filter(s=>['court','leithanien'].includes(s.id));
const [phase='train',round='1',size,workers='6']=process.argv.slice(2);
assert.ok(['train','valid','test','pilot'].includes(phase)&&/^[1-9][0-9]?$/.test(round));
const n=Number(size??(phase==='train'?72:48));
assert.ok(Number.isInteger(n)&&n>0&&n<=300&&Number(workers)<=10);
const id='squad-'+round,dir=join(base,'runs/desktop-lab',id);
mkdirSync(join(dir,'rows'),{recursive:true});
const save=(k,v)=>{
  const path=join(dir,k+'.json');
  writeFileSync(path+'.tmp',JSON.stringify(v)+'\n');
  for(let attempt=0;;attempt++){
    try{renameSync(path+'.tmp',path);break;}catch(e){
      if(!['EPERM','EBUSY','EACCES'].includes(e.code)||attempt>=8)throw e;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,10*(attempt+1));
    }
  }
};
const policy='squad-plan';
const model=['valid','test'].includes(phase)?read(join(dir,'model.json')):null;
const sources=['lib/desktop-onnx.mjs','lib/squad-pool.mjs','lib/squad-worker.mjs','lib/'+policy+'.mjs',
  'lib/squad-command.mjs','lib/squad-links.mjs','lib/court-layout.mjs',
  'lib/native-style-sim.mjs','lib/keepers-layout.mjs','lib/relay-sequence.mjs','lib/preset-policy.mjs',
  'lib/preset-formation.mjs','lib/relay-fit.mjs','client/data/styles.json','tools/squad-run.mjs',
  '.runtime/alpha/training/econ/score7.mjs',...['models/alpha-ark/econ-v0.3.0','models/alpha-ark/scorer.onnx',
    'models/alpha-ark/placement.onnx','harness/adapters/alpha_layout.py'].map(k=>'.runtime/ark-full/ArkHarness/'+k)];
const plan={id,phase,n,mode:'mode_single_20',weights:'econ-v0.3.0',placement:'desktop-onnx',deploy:false,
  sources:Object.fromEntries(sources.map(k=>[k,hash(join(base,k))])),model:model?hash(join(dir,'model.json')):null};
if(model)assert.deepEqual(plan.sources,read(join(dir,'train.json')).sources);
if(existsSync(join(dir,phase+'.json')))assert.deepEqual(read(join(dir,phase+'.json')),plan);
else save(phase,plan);
const start=Date.now(),jobs=[],totals={};
const variants=model?['base','full','learned']:['base','full'];
let done=0;
function record(v){
  if(!totals[v.id])totals[v.id]={};
  for(const [key,x] of Object.entries(v.out)){
    const r=totals[v.id][key]??={n:0,win:0,both:0,formed:0,high:0,max:0,changed:0,pairs:0};
    r.n++;r.win+=+x.win;r.both+=+x.both;
    r.formed+=+(x.both&&x.rounds.at(-1).formed);r.high+=+(x.both&&x.target>500);
    r.max=Math.max(r.max,x.target);r.pairs+=x.counters.pairs;r.changed+=+!!x.changes.length;
  }
  done++;
}
for(let i=0;i<n;i++)for(const [j,style] of catalog.entries()){
  const key=phase+'-'+style.id+'-'+i;
  const first=2000000000+Number(round)*1000000+['train','valid','test','pilot'].indexOf(phase)*200000+j*90000+i*250;
  const path=join(dir,'rows',key+'.json');
  if(existsSync(path))record(read(path));else jobs.push({key,phase,style,first,variants});
}
function status(){
  const v={phase,done,total:2*n,seconds:Math.round((Date.now()-start)/1000),totals};
  save('status',v);
  if(done%24===0||done===2*n)console.log(JSON.stringify(v));
}
status();
await pool(jobs,{workers:Number(workers),policy,model},v=>{record(v);save('rows/'+v.key,v);status();});
assert.equal(done,2*n);
