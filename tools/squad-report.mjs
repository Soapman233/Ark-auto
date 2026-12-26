// Export a frozen, offline-only specialist. Reconstruct its acceptance scores
// before writing anything, including when reusing a previously packaged batch.
import assert from 'node:assert/strict';
import {createHash,randomUUID} from 'node:crypto';
import {existsSync,mkdirSync,readFileSync,readdirSync,renameSync,writeFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {rankScore} from '../lib/bond-ranker.mjs';
import {audit,squadIndex} from '../lib/squad-audit.mjs';
import {replay} from './keepers-report.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const read=f=>JSON.parse(readFileSync(f,'utf8'));
const ids=['court','leithanien'];
function verifyCommands(dir,phase,result,trace=false){
  const file=join(dir,phase+(trace?'-trace':'')+'-commands.json');
  if(!existsSync(file))return;
  // Reproduce the command report without overwriting the original evidence.
  const module=trace?'squad_trace_commands':'squad_commands';
  const script='import sys,json,pathlib;sys.path.insert(0,sys.argv[1]);import '+module+' as c;'+
    'print(json.dumps(c.replay(pathlib.Path(sys.argv[2]),sys.argv[3])))';
  const run=spawnSync(join(root,'.runtime/ark-full/ArkHarness/runtime/python.exe'),
    ['-I','-B','-X','utf8','-c',script,join(root,'tools'),dir,phase],
    {windowsHide:true,encoding:'utf8',timeout:60000,maxBuffer:16*1024*1024,
      env:{...process.env,ARK_DESKTOP_REPLAY_ROOT:root}});
  if(run.error)throw run.error;
  assert.equal(run.status,0,run.stderr);
  const report=JSON.parse(run.stdout);
  assert.deepEqual(report,read(file),'命令复核结果已变化，请重新生成命令报告');
  assert.equal(report.modelSha256,result.modelSha256);
  assert.equal(report.openings,result.openings);
  assert.equal(report.deployed,false);
  if(trace)for(const id of ids){
    const stats=report.stats[id];
    assert.equal(stats.adopted||0,result.byStyle[id].learned.changed);
    assert.equal(stats.proposals||0,(stats.decoded||0)+(stats.blocked||0));
  }
  return {decoded:report.decisions.length,blocked:report.blocked.length,complete:report.complete};
}
function save(file,data){
  const tmp=file+'.'+randomUUID()+'.tmp';
  writeFileSync(tmp,data,{flag:'wx'});
  renameSync(tmp,file);
}

export function buildReport(index,phase='valid'){
  const batch='squad-'+squadIndex(index),dir=join(root,'runs/desktop-lab',batch);
  assert.ok(['valid','test'].includes(phase));
  const result=audit(dir,phase);
  assert.deepEqual(result,read(join(dir,phase+'-result.json')),'验收统计与逐局复核结果不一致');
  const modelFile=join(dir,'model.json'),bytes=readFileSync(modelFile);
  assert.equal(createHash('sha256').update(bytes).digest('hex'),result.modelSha256);
  const model=JSON.parse(bytes.toString('utf8'));
  assert.equal(model.plan,batch);
  assert.deepEqual(model.supportedStyles,ids);
  assert.equal(model.deployed,false);
  const checks=[],rows=join(dir,'rows');
  for(const file of readdirSync(rows).filter(f=>f.startsWith(phase+'-')&&f.endsWith('.json')).sort()){
    const {id,out:{learned}}=read(join(rows,file));
    if(!learned.first)continue;
    const x=learned.first.x,score=rankScore(model,x);
    checks.push({style:id,x,score,take:learned.changes.length>0});
  }
  assert.deepEqual(checks,read(join(dir,phase+'-checks.json')),'校验样本与验收轨迹不一致');
  for(const id of ids)assert.ok(checks.some(c=>c.style===id),'缺少校验样本 '+id);
  const replayed=replay(root,modelFile,checks);
  const commands=Number(index)>=6?verifyCommands(dir,phase,result):undefined;
  const trace=Number(index)>=8?verifyCommands(dir,phase,result,true):undefined;
  // Keep the other strategies at their original batch and sample counts.
  const coverage=read(join(root,'client/data/coverage.json'));
  const catalog=read(join(root,'client/data/styles.json')).filter(s=>s.status==='rules');
  assert.equal(coverage.schema,1);
  assert.deepEqual(Object.keys(coverage.styles).sort(),catalog.map(s=>s.id).sort());
  const which=phase==='test'?'独立测试集':'验证集';
  const report=['# '+batch+' 单人 N20 '+which,'',
    '本批离线筛选'+(result.pass?'通过':'未通过')+'。共 '+result.train+' 个训练开局，'+
    result.examples+' 条训练样本。'+which+'包含 '+result.openings+' 个独立开局。','',
    '同一开局的两条路线均使用桌面端 ONNX 布阵。箭头左侧是基线，右侧是候选模型筛选后的结果。双通要求主线和隐藏战都通关，成型按终局整备末统计。','',
    '|流派|介入局|换人后留场并增层|主线|双通|成型且双通|主盟约超 500 层且双通|主盟约最高层|离线筛选|',
    '|---|---:|---:|---:|---:|---:|---:|---:|---|'];
  for(const id of ids){
    const {base,learned:v}=result.byStyle[id];
    const {n,changed,both,formedBoth,max}=v;
    const pass=result.stylePass[id];
    coverage.styles[id]={batch,samples:model.styleCounts[id],n,changed,both,formedBoth,max,pass,
      phase,batchPass:result.pass,commands,trace};
    const compare=k=>base[k]+' → '+v[k];
    report.push('|'+[catalog.find(s=>s.id===id).name,changed+'/'+n,v.growing,
      ...['win','both','formedBoth','targetHigh','max'].map(compare),pass?'通过':'未通过'].join('|')+'|');
  }
  report.push('','## 同开局退步检查','',
    '每个流派需至少介入 4 局，至少一次换人后同一干员留到下一回合且主盟约增层。主线、双通、成型双通和高层成绩均不得在任何开局退步。还需增加成型双通、主盟约超 500 层双通或成型且满层双通中的至少一项。','',
    '|流派|丢主线|丢双通|丢成型双通|丢高层或满层|','|---|---:|---:|---:|---:|');
  for(const id of ids){
    const v=result.byStyle[id].learned;
    report.push('|'+[catalog.find(s=>s.id===id).name,v.mainLoss,v.bothLoss,v.formedLoss,v.highLoss].join('|')+'|');
  }
  report.push('','同一开局可以在多列计数。高层退步也包括原本至少一个生效盟约超过 500 层且双通，改动后未能保住这一成绩。');
  report.push('',commands?'首条分歧命令可解码 '+commands.decoded+' 条，阻断 '+commands.blocked+
    ' 条。':'本批缺少首条分歧命令的离线复核记录。',
    '',trace?'对所有实际介入的模拟对局重新编排专项指令。可解码 '+trace.decoded+' 条，阻断 '+trace.blocked+
      ' 条。'+(trace.complete?'全程专项命令预检通过。':'存在未通过或未覆盖的操作。'):'本批未复核后续专项命令。',
    '以上检查不含实机画面识别和点击回执。',
    '','客户端 Python 复算 '+replayed.checked+' 条评分及选择，最大绝对误差为 '+replayed.maxError+
    '。以上为指定卡池条件下的离线模拟。客户端仅载入专项模型复算评分，实机继续使用 AlphaArk 0.3.0。','',
    '[逐项验收结果]('+phase+'-result.json) · [逐局得失]('+phase+'-changes.json)','',
    '模型 SHA-256 为 `'+result.modelSha256+'`。','');
  return {dir,bytes,coverage,checks,report:report.join('\n'),replayed,pass:result.pass};
}

if(process.argv[1]===fileURLToPath(import.meta.url)){
  const [index,phase='valid']=process.argv.slice(2);
  const {dir,bytes,coverage,checks,report,replayed,pass}=buildReport(index,phase);
  const out=join(dir,'client-data');
  mkdirSync(join(out,'lab'),{recursive:true});
  save(join(out,'lab/model.json'),bytes);
  save(join(out,'lab/checks.json'),JSON.stringify(checks)+'\n');
  save(join(out,'coverage.json'),JSON.stringify(coverage)+'\n');
  save(join(dir,phase+'-client.md'),report);
  console.log({out,phase,pass,deployed:false,...replayed});
}
