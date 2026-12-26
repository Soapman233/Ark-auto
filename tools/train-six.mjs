// Use the isolated CUDA environment when present. Keep the reference
// simulator and older rankers on their original, CPU-only environment.
import {existsSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const cwd=fileURLToPath(new URL('../',import.meta.url));
const python=env=>fileURLToPath(new URL('../.runtime/'+env+'/'+
  (process.platform==='win32'?'Scripts/python.exe':'bin/python'),import.meta.url));
const invoke=(exe,args)=>{
  const run=spawnSync(exe,args,{cwd,stdio:'inherit',windowsHide:true});
  if(run.error)throw run.error;
  if(run.status!==0)process.exit(run.status??1);
};
const args=process.argv.slice(2);
if(['prepare','select','test','replay','report'].includes(args[0])){
  if(args.length!==1)throw Error('该步骤不接受其他参数');
  invoke(process.execPath,args[0]==='report'?['tools/silver-six-report.mjs']:['tools/silver-six.mjs',args[0]]);
}else{
  const cuda=python('training-cuda'),cpu=python('placement-env');
  const selected=existsSync(cuda)?cuda:cpu;
  if(!existsSync(selected))throw Error('需要先安装训练环境，见 docs/四合院显卡训练.md');
  invoke(selected,['-B','-X','utf8','tools/train_silver_six.py',...args]);
}
