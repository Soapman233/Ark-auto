import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
import {readFileSync} from 'node:fs';
import {storage} from '../lib/webtrain-storage.mjs';
import {validate} from '../lib/special-plan.mjs';

const home=fileURLToPath(new URL('../runs/webtrain/',import.meta.url));
const archive=storage(join(home,'special')),all=storage(home);
const continuation=archive.has('complete')&&archive.read('complete').state==='budget';
const previous=storage(join(home,'special-next'));
const brick=continuation&&previous.has('complete')&&previous.read('complete').state==='stable';
const dir=join(home,brick?'special-brick':continuation?'special-next':'special'),store=storage(dir);
const [action='start']=process.argv.slice(2);
function display(s){
  console.log('['+s.updatedAt.slice(11,19)+' UTC] 专项 '+s.state+' · 第 '+s.cycle+'/'+s.cycles+' 轮 · '+
    s.seeds+' 个开局 · '+s.games+' 条轨迹'+(s.batchSize?' · 本批 '+s.batchDone+'/'+s.batchSize:''));
  console.log(s.message);
}
async function main(){
  if(action==='pause'){all.pause();console.log('已请求安全暂停。');return;}
  if(action==='status'||action==='view'){
    const current=store.has('status')?store:brick?previous:archive;
    if(!current.has('status'))throw Error('专项作业尚未启动。');
    display(current.read('status'));
    if(action==='view')execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-WindowStyle','Hidden',
      '-Command','Invoke-Item -LiteralPath $env:ARK_PROGRESS_FILE'],{windowsHide:true,
      env:{...process.env,ARK_PROGRESS_FILE:join(current===store?dir:join(home,brick?'special-next':'special'),'progress.html')}});
    return;
  }
  if(action!=='start')throw Error('用法 node tools/special.mjs start|pause|status|view');
  const c=validate(JSON.parse(readFileSync(new URL('../special.config.json',import.meta.url),'utf8').replace(/^\uFEFF/,'')));
  const {panel}=brick?await import('../lib/brick-panel.mjs'):await import('../lib/special-panel.mjs');
  const {run,Paused}=brick?await import('../lib/brick-engine.mjs'):await import('../lib/special-engine.mjs');
  const release=all.lock();
  try{
    const prior=brick?previous.read('complete').cycle:continuation?archive.read('complete').cycle:0;
    const s={state:'running',phase:'scan',device:'auto',cycle:prior,cycles:prior+c.cycles,patience:c.patience,stale:0,
      workers:c.workers,services:c.services,seeds:0,games:0,history:[],batchDone:0,batchSize:0,examples:{},
      coverage:{},train:{court:0,pallas:0,sargon:0,variety:0},message:'准备专项训练。'};
    if(brick)s.examples={bridge:0,protect:0,relay:0};
    let last=0;
    function update(force){
      if(!force&&Date.now()-last<3000)return;
      last=Date.now();s.updatedAt=new Date(last).toISOString();
      store.write('status',s);
      const script='window.arkStatus='+JSON.stringify(s).replaceAll('<','\\u003c')+';\n';
      store.text('progress.js',script);
      // Existing open dashboards poll this presentation file. Never change
      // archived checkpoints, status, comparison, or the completed result.
      if(continuation&&!brick)archive.text('progress.js',script);
      display(s);
    }
    const html=panel();
    store.text('progress.html',html);
    if(continuation&&!brick){
      archive.text('final.js','window.arkStatus='+JSON.stringify(archive.read('complete')).replaceAll('<','\\u003c')+';\n');
      archive.text('final.html',html.replace('./progress.js?', './final.js?'));
      archive.text('progress.html',html);
    }
    process.env.ARK_PLACEMENT_DEVICE='cpu';process.env.ARK_PLACEMENT_BATCH='1';
    all.resume();
    process.on('SIGINT',all.pause);
    try{
      update(true);
      await run({store,main:storage(join(home,'main')),dir,c,s,paused:all.paused,update,
        archive:continuation?archive:null,previous});
    }catch(e){
      s.state=e instanceof Paused?'paused':'failed';
      s.message=(e.message||'已安全暂停，启动专项训练可从存档继续。').slice(0,700);
      update(true);
      if(s.state==='failed')throw e;
    }finally{process.off('SIGINT',all.pause);}
  }finally{release();}
}
main().catch(e=>{console.error(e.stack);process.exitCode=1;});
