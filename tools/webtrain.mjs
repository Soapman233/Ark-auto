import {readFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {storage} from '../lib/webtrain-storage.mjs';
import {panel} from '../lib/webtrain-panel.mjs';
import {validateConfig} from '../lib/webtrain-plan.mjs';

const root=fileURLToPath(new URL('../',import.meta.url)),home=join(root,'runs','webtrain');
const all=storage(home);
function load(file){
  return validateConfig(JSON.parse(readFileSync(file,'utf8').replace(/^\uFEFF/,'')));
}
function startState(c){
  return {name:c.name,workers:c.workers,services:c.services,device:c.device,cycle:0,patience:c.patience,stale:0,
    maxSeeds:c.maxSeeds,seeds:0,games:0,batchSize:0,batchDone:0,train:{},coverage:{},history:[],
    state:'ready',phase:'prepare',message:'准备就绪。启动后自动保存并逐轮验证。',updatedAt:new Date().toISOString()};
}
function publish(store,s){
  store.write('status',s);
  store.text('progress.js','window.arkStatus='+JSON.stringify(s).replaceAll('<','\\u003c')+';\n');
}
function display(s){
  console.log('['+s.updatedAt.slice(11,19)+' UTC] '+s.name+' '+s.state+' · 第 '+s.cycle+' 轮 · '+
    s.seeds+'/'+s.maxSeeds+' 开局 · '+s.games+' 条开发轨迹'+(s.batchSize?' · 本批 '+s.batchDone+'/'+s.batchSize:''));
  console.log(s.message);
  if(s.comparison)for(const [k,r] of Object.entries(s.comparison))
    console.log(k,'双通',r.hidden+'/'+r.games,'高层双通',r.doubleHigh,'多高层',r.multi,'四合院999',r.courtCap);
}
async function main(){
  const [action='start',...args]=process.argv.slice(2);
  if(action==='pause'){
    all.pause();
    console.log('已发出暂停请求。正在执行的对局或拟合完成并保存后自动退出。');
    return;
  }
  if(!['start','status','plan','pilot','view'].includes(action)||args.length&&
    (args.length!==2||args[0]!=='--config'||action==='pilot'))
    throw Error('用法 node tools/webtrain.mjs start|pause|status|plan|pilot|view [--config 文件]');
  const file=args.length?resolve(args[1]):join(root,action==='pilot'?'webtrain.pilot.json':'webtrain.config.json');
  const c=load(file);
  const dir=join(home,c.name),store=storage(dir);
  const state=startState(c);
  console.log('网页引擎训练 · '+file+'\n看板 '+join(dir,'progress.html'));
  if(action==='status'||action==='view'){
    display(store.has('status')?store.read('status'):state);
    if(action==='view'){
      if(!store.has('status'))throw Error('请先启动一次网页训练或运行 plan。');
      execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-WindowStyle','Hidden','-Command',
        'Invoke-Item -LiteralPath $env:ARK_PROGRESS_FILE'],{windowsHide:true,
        env:{...process.env,ARK_PROGRESS_FILE:join(dir,'progress.html')}});
    }
    return;
  }
  const release=all.lock();
  try{
    store.text('progress.html',panel());
    if(action==='plan'){
      console.log('初始采样',c.initialSeeds,'每轮验证',c.batchSize,'独立对照',c.holdoutSize);
      console.log('最低开局',c.minSeeds,'连续无晋级轮数',c.patience,'最多',c.maxSeeds,'新开局');
      if(!store.has('status'))publish(store,state);
      return;
    }
    all.resume();
    let last=0;
    function update(force=false){
      if(!force&&Date.now()-last<3000)return;
      last=Date.now();state.updatedAt=new Date(last).toISOString();
      publish(store,state);
      display(state);
    }
    const pause=()=>{all.pause();console.log('正在暂停，请等待本批已领取的开局写入存档。');};
    process.on('SIGINT',pause);
    try{
      state.state='running';
      state.message='检查网页引擎、历史数据和训练环境。';
      update(true);
      process.env.ARK_PLACEMENT_DEVICE='cpu';
      process.env.ARK_PLACEMENT_BATCH='1';
      const {execute}=await import('../lib/webtrain-engine.mjs');
      await execute({c,store,dir,status:state,update,paused:all.paused});
    }catch(e){
      const paused=e.constructor.name==='Paused';
      state.state=paused?'paused':'failed';
      state.message=(e.message||'已暂停，再次启动将从存档继续。').slice(0,800);
      update(true);
      if(!paused)throw e;
    }finally{process.off('SIGINT',pause);}
  }finally{release();}
}
main().catch(e=>{console.error(process.env.ARK_DEBUG?e.stack:e.message);process.exitCode=1;});