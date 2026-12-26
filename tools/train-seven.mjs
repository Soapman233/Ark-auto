// Reuse valid seed archives, and keep old rounds and the web default intact.
import {existsSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const cwd=fileURLToPath(new URL('../',import.meta.url));
const python=env=>fileURLToPath(new URL('../.runtime/'+env+'/'+
  (process.platform==='win32'?'Scripts/python.exe':'bin/python'),import.meta.url));
const run=(exe,...args)=>{
  const r=spawnSync(exe,args,{cwd,stdio:'inherit',windowsHide:true});
  if(r.error)throw r.error;
  if(r.status!==0)process.exit(r.status??1);
};
const node=(name,...args)=>run(process.execPath,'tools/'+name+'.mjs',...args);
const action=process.argv[2]??'all';
if(!['all','fit','check'].includes(action)||process.argv.length>3)
  throw Error('用法 npm run train:silver7 -- all|fit|check');
if(action!=='check'){
  const cuda=python('training-cuda'),cpu=python('placement-env');
  const env=existsSync(cuda)?cuda:cpu;
  if(!existsSync(env))throw Error('请先安装本地训练环境，见 docs/四合院显卡训练.md');
  if(action==='all')node('seven-collect');
  node('seven','prepare');
  run(env,'-B','-X','utf8','tools/train_seven.py');
  node('seven','select');
}
if(action!=='fit'){
  node('seven','test');
  node('seven','stress');
  node('seven-coverage');
  node('seven-report');
  if(action==='check')node('seven-check');
}
