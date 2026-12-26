// Offline N20 workflow. Never starts a deployment or a device backend.
import {readFileSync,existsSync,writeFileSync,mkdirSync} from 'node:fs';
import {join,dirname,resolve,relative,isAbsolute} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {audit,squadIndex} from '../lib/squad-audit.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const repo=resolve(root),read=f=>JSON.parse(readFileSync(f,'utf8'));
const digest=b=>createHash('sha256').update(b).digest('hex');
const runtime=join(root,'.runtime/ark-full/ArkHarness/runtime/python.exe');

export function archive(dir){
  const plan=read(join(dir,'train.json')),model=read(join(dir,'model.json'));
  assert.equal(model.plan,plan.id);
  for(const [path,expected] of [...Object.entries(plan.sources),...Object.entries(model.digests)]){
    const file=resolve(repo,path),rel=relative(repo,file);
    assert.ok(rel&&!rel.startsWith('..')&&!isAbsolute(rel));
    if(path.startsWith('.runtime/')){
      assert.equal(digest(readFileSync(file)),expected,path);
      continue;
    }
    const dest=join(dir,'src',rel);
    if(existsSync(dest)){
      assert.equal(digest(readFileSync(dest)),expected,rel);
      continue;
    }
    const bytes=readFileSync(file);
    assert.equal(digest(bytes),expected,rel);
    mkdirSync(dirname(dest),{recursive:true});
    writeFileSync(dest,bytes,{flag:'wx'});
  }
}

function run(file,...args){
  const python=file.endsWith('.py');
  const env={...process.env};
  delete env.ARK_DESKTOP_REPLAY_ROOT;
  const cmd=python?runtime:process.execPath;
  const flags=python?['-I','-B','-X','utf8']:['--disable-warning=ExperimentalWarning'];
  const p=spawnSync(cmd,[...flags,join(root,'tools',file),...args.map(String)],{
    cwd:repo,windowsHide:true,stdio:'inherit',env});
  if(p.error)throw p.error;
  assert.equal(p.status,0,file+' 执行失败');
}
export function cycle(index,trainSize,validSize,workers){
  const n=squadIndex(index);
  assert.ok(n>=10);
  for(const v of [trainSize,validSize])assert.ok(Number.isSafeInteger(v)&&v>=48&&v<=300);
  assert.ok(Number.isSafeInteger(workers)&&workers>=1&&workers<=10);
  const dir=join(repo,'runs','desktop-lab','squad-'+n);
  if(!existsSync(join(dir,'model.json'))){
    run('squad-run.mjs','train',n,trainSize,workers);
    run('squad-fit.mjs',n);
  }
  assert.equal(read(join(dir,'train.json')).n,trainSize);
  archive(dir);
  run('squad-run.mjs','valid',n,validSize,workers);
  run('squad-accept.mjs',n,'valid');
  const result=audit(dir,'valid');
  run('squad-action-trace.mjs',n,'valid');
  run('squad_commands.py',dir,'valid');
  run('squad_trace_commands.py',dir,'valid');
  run('squad-report.mjs',n,'valid');
  const commands=read(join(dir,'valid-commands.json')),trace=read(join(dir,'valid-trace-commands.json'));
  return {batch:n,eligible:result.pass&&commands.complete&&trace.complete,
    stylePass:result.stylePass,deployed:false,modelSha256:result.modelSha256};
}

if(process.argv[1]===fileURLToPath(import.meta.url)){
  const [index,t='180',v='160',w='7']=process.argv.slice(2);
  console.log(cycle(index,Number(t),Number(v),Number(w)));
}
