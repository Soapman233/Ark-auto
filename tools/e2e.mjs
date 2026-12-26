// Offline paired acceptance run. The field worker starts two independent Match
// instances per seed and uses the engine's terminal result, including hidden losses.
import {parseArgs} from 'node:util';
import {randomInt,createHash} from 'node:crypto';
import {mkdirSync,mkdtempSync,readFileSync,writeFileSync} from 'node:fs';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {join} from 'node:path';
import {Worker} from 'node:worker_threads';
import {version,describe} from '../lib/study.mjs';
import {fieldAdvice,supported} from '../lib/field-q.mjs';
import {installedModels,startPlacement} from '../lib/models.mjs';

const pinned='1797743991094';
const root=fileURLToPath(new URL('../',import.meta.url));
const help='node tools/e2e.mjs [--seed 892001 --count 8 | --seeds 892001,892101] [--workers 2] [--report '+pinned+']\n'+
  '离线 N15 昆图斯，默认随机选择连续 8 个种子。每个种子分别从开局运行基础策略和冻结 Q 策略，共 16 局。';

function integer(input,max,label){
  if(!/^[1-9]\d*$/.test(String(input))||Number(input)>max)throw Error(label+' 必须为 1 至 '+max+' 的整数');
  return Number(input);
}

export function makeSeeds(args,saved){
  if(args.seeds!=null&&(args.seed!=null||args.count!=null))throw Error('--seeds 不能和 --seed 或 --count 混用');
  const reserved=new Set([...saved.train,...saved.before,...saved.after].map(r=>r.seed));
  const limit=1_900_000_000;
  let seeds;
  if(args.seeds!=null){
    seeds=args.seeds.split(/[,，]/).map(x=>integer(x.trim(),limit,'种子'));
    integer(seeds.length,256,'种子数');
  }else{
    const count=integer(args.count??8,256,'种子数');
    do {
      const start=integer(args.seed??randomInt(1,limit-count+2),limit-count+1,'起始种子');
      seeds=Array.from({length:count},(_,i)=>start+i);
    }while(args.seed==null&&seeds.some(x=>reserved.has(x)));
  }
  if(new Set(seeds).size!==seeds.length) throw Error('种子不可重复');
  const conflict=seeds.find(x=>reserved.has(x));
  if(conflict!=null) throw Error('种子 '+conflict+' 与本次策略训练或选型重叠');
  return seeds;
}

export function checkEpisode(row,seed,q){
  if(row.seed!==seed||!row.steps?.length||row.steps.length>15||!Number.isInteger(row.passed)||
    row.steps.at(-1).layersAfter!==row.layers||![0,1].includes(row.steps.length-row.passed)||
    row.win!==(row.passed>=14)||row.hiddenReached!==(row.steps.length===15)||row.hiddenCleared!==(row.passed===15)){
    throw Error('种子 '+seed+' 结算记录不完整');
  }
  for (const [i,s] of row.steps.entries()){
    if(s.round!==i+1||s.update||!s.actions?.includes(s.action)||s.action!==supported(q,s.key,s.actions)||
      !Number.isFinite(s.hpAfter)||!Number.isFinite(s.layersAfter)||!Array.isArray(s.board)||!Array.isArray(s.events)){
      throw Error('种子 '+seed+' 第 '+(i+1)+' 回合与冻结策略或结算记录不符');
    }
  }
}

export function decisions(row){
  const turns=[];
  for(const s of row.steps){
    const changes=[];
    if(s.round===1)changes.push(s.board.map(([n])=>n).join('、'));
    if(s.shopAfter>s.shop)changes.push('商店升至'+s.shopAfter+'级');
    if(s.action==='duplicate')changes.push('优先补'+s.events.find(e=>e.method==='buy').detail);
    if(s.action==='rehearse')changes.push('试排站位');
    for(const e of s.events) if(e.method==='useCommand')changes.push('变换'+(e.detail??'手牌'));
    if(s.round>=14) changes.push((s.round===14?'主首领':'隐藏')+' '+s.layersAfter+'层');
    if(changes.length)turns.push('R'+s.round+' '+changes.join('，'));
  }
  return turns.join(' / ');
}

function summary(rows){
  const {fallback,...stats}=describe(rows,1000);
  const sum=k=>rows.reduce((n,r)=>n+r[k],0);
  return {...stats,meanLayers:sum('layers')/rows.length,actionFailures:sum('actionFailures'),placementFallbacks:sum('placementFallbacks')};
}

export function compare(pairs){
  if(!pairs.length||pairs.some(p=>p.before.seed!==p.seed||p.after.seed!==p.seed||p.before.firstWave!==p.after.firstWave)){
    throw Error('缺少同种子、同首波的成对记录');
  }
  const before=summary(pairs.map(x=>x.before)),after=summary(pairs.map(x=>x.after));
  const deltas=pairs.map(p=>p.after.layers-p.before.layers);
  return {before,after,
    higher:deltas.filter(d=>d>0).length,equal:deltas.filter(d=>d===0).length,lower:deltas.filter(d=>d<0).length,
    meanDelta:deltas.reduce((s,d)=>s+d,0)/pairs.length,
    changed:pairs.filter(p=>p.after.steps.some((s,i)=>s.action!==p.before.steps[i]?.action)).length};
}

const outcome=r=>(r.win?'主胜':'主败')+' · '+(r.hiddenCleared?'隐藏胜':r.hiddenReached?'隐藏败':'未进隐藏')+' · '+r.layers+'层';
function markdown({sourceRun,base,pairs,summary:s}){
  const lines=['# N15 昆图斯离线验收','',
    '固定 #05 地图、鳍和首次商店，后续波次与商店由引擎生成。全程离线模拟，未连接游戏客户端。',
    '训练记录 '+sourceRun+'。训练前使用 '+base+'，训练后在相同基础策略上加入冻结 Q 表。','',
    '|策略|局数|主胜|进入隐藏|隐藏胜|胜局千层|胜局层数中位数|全部平均层数|动作失败|站位回退|',
    '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|'];
  for(const [label,r] of [['训练前',s.before],['训练后',s.after]]){
    lines.push('|'+[label,r.games,r.wins,r.reached,r.hidden,r.hits,r.median??'—',r.meanLayers.toFixed(2),r.actionFailures,r.placementFallbacks].join('|')+'|');
  }
  lines.push('','同种子决策有变化的共 '+s.changed+' 对。层数上升 '+s.higher+' 对，持平 '+s.equal+' 对，下降 '+s.lower+' 对，平均变化 '+s.meanDelta.toFixed(2)+' 层。','');
  for(const {seed,before,after} of pairs){
    lines.push('## [种子 '+seed+' 的逐回合日志]('+seed+'.json)','');
    for(const [label,r] of [['训练前',before],['训练后',after]]){
      lines.push('**'+label+'** '+outcome(r)+'。'+decisions(r),'');
    }
  }
  return lines.join('\n');
}

// Keep one model instance per worker. Every request creates and disposes a fresh
// match. Fail the whole comparison if either member of a pair is missing.
function execute(worker,seed,q){
  return new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>done(Error('种子 '+seed+' 超时')),180000);
    const receive=msg=>done(msg.error?Error(msg.error):null,msg.row);
    const exited=code=>done(Error('模拟线程提前退出 '+code));
    function done(error,row){
      clearTimeout(timeout);
      worker.off('message',receive).off('error',done).off('exit',exited);
      if(error)reject(error);else resolve(row);
    }
    worker.once('message',receive).once('error',done).once('exit',exited);
    worker.postMessage({seed,q,epsilon:0});
  });
}

async function main(){
  const {values:args}=parseArgs({options:{...Object.fromEntries(['seeds','seed','count','workers','report'].map(k=>[k,{type:'string'}])),help:{type:'boolean'}}});
  if(args.help)return console.log(help);
  const sourceRun=args.report??pinned;
  if(!/^\d{13}$/.test(sourceRun))throw Error('请指定 13 位训练记录编号');
  const path=join(root,'.runtime','experiments','field-rl',sourceRun+'.json');
  const raw=readFileSync(path),saved=JSON.parse(raw);
  if(saved.version!==version||saved.run!==sourceRun||!saved.updates||!saved.q||!Object.keys(saved.q).length)throw Error('模型编号、版本或 Q 表不符');
  fieldAdvice(saved,{round:1,hp:24,shop:1},{candidate:true});
  const {base,q}=saved;
  if(base!=='rules'&&!installedModels().includes(base))throw Error('缺少基础模型 '+base+'，请先运行 npm run setup:alpha');
  const seeds=makeSeeds(args,saved),workers=Math.min(seeds.length,integer(args.workers??2,4,'并行数'));
  const dir=join(root,'runs','e2e');
  mkdirSync(dir,{recursive:true});
  const output=mkdtempSync(join(dir,Date.now()+'-'));
  const meta={offline:true,version,sourceRun,base,selected:saved.selected,trainingSHA256:createHash('sha256').update(raw).digest('hex'),workers,seeds,updates:0};
  const write=(file,obj)=>writeFileSync(join(output,file),JSON.stringify(obj,null,2)+'\n');
  write('config.json',meta);
  console.log('离线 N15 昆图斯，'+seeds.length+' 对，'+seeds.length*2+' 局。输出目录',output);
  const pool=[],pairs=[],service=base==='alpha_full'?startPlacement():null;
  try{
    const port=await service?.ready;
    let index=0;
    await Promise.all(Array.from({length:workers},async()=>{
      const worker=new Worker(new URL('../lib/field-episode.mjs',import.meta.url),{workerData:{version,base,port}});
      pool.push(worker);
      while(index<seeds.length){
        const i=index++,seed=seeds[i];
        const before=await execute(worker,seed,{});
        checkEpisode(before,seed,{});
        const after=await execute(worker,seed,q);
        checkEpisode(after,seed,q);
        if(before.firstWave!==after.firstWave)throw Error('种子 '+seed+' 首波不一致');
        const pair={seed,before,after};
        write(seed+'.json',pair);
        pairs[i]=pair;
        console.log(seed,outcome(before),'→',outcome(after),decisions(after));
      }
    }));
  }finally{
    await Promise.all(pool.map(w=>w.terminate()));
    service?.close();
  }
  const summary=compare(pairs);
  writeFileSync(join(output,'report.md'),markdown({sourceRun,base,pairs,summary}));
  write('summary.json',{...meta,summary,status:'done'});
  console.table({训练前:summary.before,训练后:summary.after});
  console.log('平均层数变化',summary.meanDelta.toFixed(2),'决策变化',summary.changed+'/'+pairs.length,'报告',join(output,'report.md'));
}

if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url){
  main().catch(error=>{console.error(error.message);process.exitCode=1;});
}
