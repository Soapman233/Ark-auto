// node tools/lineup-accept.mjs <run directory>
// Baseline checks use the released folder; only this offline verifier reads
// handoff.json. Never give the application a candidate or a device address.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync,mkdirSync,readFileSync,renameSync,writeFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {rankScore} from '../lib/bond-ranker.mjs';
import {features,stages,styles,wants} from '../lib/lineup-policy.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
// Follow the same version as the local launcher. Parse a constrained basename,
// never execute the script or pick a newer, unverified build by directory date.
export function packageRoot(base,explicit){
  if(explicit)return resolve(explicit);
  const launcher=join(base,'启动卫戍助手.cmd');
  const file=existsSync(launcher)?readFileSync(launcher,'utf8'):'';
  const active=/^set "ARK_DESKTOP=dist[\\/](ArkAuto-Joint\d+-Alliance13-win-x64)\.exe"\r?$/m.exec(file);
  if(active && existsSync(join(base,'dist',active[1])))return join(base,'dist',active[1]);
  const joint=join(base,'dist/ArkAuto-Joint-win-x64');
  return existsSync(joint)?joint:join(base,'dist/ArkAuto-win-x64');
}
export const release=packageRoot(root,process.env.ARK_DESKTOP_REPLAY_ROOT);
const kit='.runtime/ark-full/ArkHarness/';
const python=join(release,kit,'runtime/python.exe');
const model='econ-v0.3.0',tolerance=1e-8;
const load=file=>JSON.parse(readFileSync(file,'utf8').replace(/^\uFEFF/,''));
const hash=file=>createHash('sha256').update(readFileSync(file)).digest('hex');
const networkFiles=['training/econ/full/cands.mjs','training/econ/full/attn/attn.mjs',
  'training/econ/full/diy.mjs','training/econ/score7.mjs','data/pool/diy_pool.json'];

export function verifyPackage(){
  const files=['client/data/styles.json','client/data/pool.json','client/data/examples.json',
    ...['worker','policy','pivot','clock','probe','fastview'].map(name=>'tools/desktop_'+name+'.py'),
    'tools/ladder_adb.py','tools/ladder_recovery.py',...['data/catalog-newsim.json','harness/core/actions.py',
      'harness/adapters/alpha.py','harness/adapters/alpha_assets.py','harness/adapters/alpha_layout.py',
      'bridge/alpha_ark.mjs','runtime/python.exe','runtime/node.exe',
      ...networkFiles.map(file=>'engines/alpha-ark/'+file),
      ...[model,model+'.json','placement.onnx','scorer.onnx'].map(file=>'models/alpha-ark/'+file)
    ].map(file=>kit+file)];
  const sha256={};
  for(const file of files){
    sha256[file]=hash(join(release,file));
    assert.equal(sha256[file],hash(join(root,file)),'发布包与工程文件不同 '+file);
  }
  const entries=load(join(release,'client/data/styles.json'));
  assert.deepEqual(entries.filter(s=>s.status==='rules').map(s=>s.id),styles,'可执行流派或次序不一致');
  const normalized=file=>readFileSync(file,'utf8').replaceAll('\r\n','\n');
  const differingSources=networkFiles.filter(f=>normalized(join(root,'.runtime/alpha',f))!==
    normalized(join(release,kit,'engines/alpha-ark',f)));
  return {release,sha256,exe:hash(join(release,'ArkAuto.exe')),shell:hash(join(release,'ArkAuto.dll')),
    rules:styles.length,study:entries.filter(s=>s.status==='study').length,
    sourceParity:differingSources.length===0,differingSources,
    note:'比较网页与客户端的经济模型源文件时已统一换行。源文件不同不直接表示决策不同。'};
}

function run(cmd,args,input){
  const result=spawnSync(cmd,args,{cwd:root,windowsHide:true,encoding:'utf8',input,timeout:90000,
    maxBuffer:8*1024*1024,env:{...process.env,ARK_DESKTOP_REPLAY_ROOT:release,PYTHONOPTIMIZE:'',
      PYTHONDONTWRITEBYTECODE:'1',PYTHONUTF8:'1'}});
  if(result.error)throw result.error;
  if(result.status!==0)throw Error(args.at(-1)+' 退出异常 '+result.status+' '+result.stderr.slice(-500));
  return result;
}

function vector(v,n){
  assert.ok(Array.isArray(v)&&v.length===n&&v.every(Number.isFinite),'评分向量维度或数值无效');
}
export function verifyHandoff(h){
  assert.equal(h.format,'lineup-handoff-v1');
  assert.equal(h.deploy,false,'验收只接受离线权重');
  assert.equal(h.model,model);
  assert.equal(typeof h.eligible,'boolean');
  assert.deepEqual(h.ids,styles,'预选 ID 或顺序不匹配');
  assert.ok(Array.isArray(h.selected)&&new Set(h.selected).size===h.selected.length);
  assert.ok(h.nets&&typeof h.nets==='object'&&!Array.isArray(h.nets));
  const names=Object.keys(h.nets);
  assert.ok(h.selected.every(s=>names.includes(s)),'选中阶段缺少权重');
  assert.ok(!h.eligible||h.selected.length,'候选没有通过的阶段');
  for(const [stage,net] of Object.entries(h.nets)){
    assert.ok(stages.includes(stage),'未知训练阶段');
    assert.equal(net.format,'bond-ranker-v1');
    assert.deepEqual(net.features,features,'特征次序不匹配');
    vector(net.mean,features.length);vector(net.scale,features.length);
    assert.ok(net.scale.every(v=>v>0),'标准差必须大于零');
    assert.ok(Array.isArray(net.w1)&&net.w1.length);
    for(const row of net.w1)vector(row,features.length);
    vector(net.b1,net.w1.length);vector(net.w2,net.w1.length);
    assert.ok(Number.isFinite(net.b2)&&Number.isFinite(net.threshold),'阈值或偏置无效');
    assert.ok(Array.isArray(net.support)&&net.support.every(i=>Number.isInteger(i)&&i>=0&&i<styles.length),
      '训练流派下标越界');
  }
  assert.ok(Array.isArray(h.probes));
  const counts=Object.fromEntries(names.map(s=>[s,0]));
  for(const p of h.probes){
    assert.ok(names.includes(p.stage)&&Number.isFinite(p.score)&&typeof p.take==='boolean','无效探针');
    vector(p.x,features.length);
    const mask=p.x.slice(-styles.length);
    assert.ok(mask.every(v=>v===0||v===1)&&mask.filter(Boolean).length===1,'探针需唯一标明流派');
    counts[p.stage]++;
  }
  assert.ok(names.every(s=>counts[s]>0),'有模型未提供评分探针');
  const request={ids:styles,nets:h.nets,probes:h.probes.map(({stage,x})=>({stage,x}))};
  // Withhold reference scores and decisions from the independent implementation.
  const answers=JSON.parse(run(python,['-B','-X','utf8','tools/lineup_shadow.py'],JSON.stringify(request)).stdout);
  assert.equal(answers.length,h.probes.length);
  let maxError=0;
  for(const [i,p] of h.probes.entries()){
    const net=h.nets[p.stage],score=rankScore(net,p.x),answer=answers[i];
    assert.ok(Number.isFinite(answer.score));
    maxError=Math.max(maxError,Math.abs(answer.score-score),Math.abs(answer.score-p.score),Math.abs(score-p.score));
    assert.ok(maxError<tolerance,'评分与探针不一致 '+i);
    assert.ok(answer.take===p.take&&wants(net,p)===p.take,'是否介入的判定不一致 '+i);
  }
  return {eligible:h.eligible,selected:h.selected,counts,probes:h.probes.length,
    scoreParity:answers.length?true:null,maxError:answers.length?maxError:null,tolerance};
}

export function accept(directory){
  const handoff=join(directory,'handoff.json');
  const checks={};
  function check(key,fn){
    try{checks[key]={ok:true,...fn()};}
    catch(e){checks[key]={ok:false,error:e.message};}
    return checks[key].ok;
  }
  if(check('package',verifyPackage)){
    check('native',()=>{
      const {stdout}=run(process.execPath,['tests/native-parity.mjs',join(release,'ArkAuto.exe')]);
      const summary=stdout.match(/共 (\d+) 个场景，(\d+) 条流派结果/);
      assert.ok(summary&&Number(summary[1])>=53&&Number(summary[2])>=795,'原生推荐测试覆盖不足');
      return {scenarios:Number(summary[1]),results:Number(summary[2])};
    });
    check('purchase',()=>{
      const {stderr}=run(python,['-B','-X','utf8','tests/preset-desktop.py']);
      const total=Number(stderr.match(/Ran (\d+) tests/)?.[1]);
      assert.ok(total>=5&&/\bOK\s*$/.test(stderr),'改购与转阵测试缺失或被跳过');
      return {tests:total,syntheticShop:true,presets:styles.length};
    });
    check('replay',()=>{
      const {stdout}=run(python,['-B','-X','utf8','tests/desktop_offline.py']);
      assert.match(stdout,/stored image: preparation, N16 R1, band_bonus/);
      const buy=stdout.match(/historical R(\d+) (buy\d+) => (buy0) 复奏/);
      assert.ok(buy,'缺少历史商店改购回放');
      return {model,frame:'N16 R1 整备，复奏',shop:{round:Number(buy[1]),from:buy[2],to:buy[3],
        style:'xiexu',name:'复奏'},note:'历史画面识别和历史商店推理使用不同记录。没有执行购买。'};
    });
    if(existsSync(handoff))check('shadow',()=>({...verifyHandoff(load(handoff)),sha256:hash(handoff)}));
  }
  const report={format:'lineup-client-v1',ok:Object.values(checks).every(c=>c.ok),checks,
    deployment:false,deployed:false,candidateLoadedByClient:false,offline:true,
    scope:'只验收发布版基线和独立评分脚本。探针通过仅说明离线评分与是否介入的判断一致。',
    unverified:['客户端实时提取训练特征和候选动作','将专项权重接入客户端决策','实机购买、撤卖、升本和布阵回执',
      '联合模拟限时整备','实机整局成型、叠层及双通']};
  mkdirSync(directory,{recursive:true});
  const out=join(directory,'client.json'),tmp=out+'.'+process.pid+'.tmp';
  writeFileSync(tmp,JSON.stringify(report,null,2)+'\n');
  renameSync(tmp,out);
  return report;
}

if(import.meta.main){
  assert.equal(process.argv.length,3,'用法 node tools/lineup-accept.mjs <训练目录>');
  const result=accept(resolve(process.argv[2]));
  console.log(JSON.stringify({ok:result.ok,deployed:false,probes:result.checks.shadow?.probes??0}));
  if(!result.ok){
    for(const [key,item] of Object.entries(result.checks))if(!item.ok)console.error(key,item.error);
    process.exitCode=1;
  }
}
