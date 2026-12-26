// Rebuild a read-only cross-run evaluation from the five completed archives.
import {readFileSync,readdirSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {chains,sustained} from '../lib/relay-sustain.mjs';
import {compareRelay} from '../lib/relay-fit.mjs';

const root=new URL('../runs/desktop-lab/',import.meta.url);
const read=p=>JSON.parse(readFileSync(new URL(p,root),'utf8').replace(/^\uFEFF/,''));
const save=(p,value)=>writeFileSync(new URL('joint-speed/'+p,root),value+'\n');
const seeds=new Set(),all=[],examples=[];
const sum=(a,f)=>a.reduce((n,x)=>n+Number(f(x)),0);
for(let i=1;i<=5;i++){
  const sub='relay-'+i+'/';
  const state=read(sub+'status.json'),s=read(sub+'summary.json'),model=read(sub+'model.json');
  const plan=read(sub+'plan.json'),joint=plan.seats===4;
  assert.equal(state.phase,'done');
  const rows=readdirSync(new URL(sub+'rows/',root)).filter(f=>f.endsWith('.json'))
    .map(f=>({...read(sub+'rows/'+f),file:f}));
  const v=rows.filter(r=>r.phase==='valid');
  for(const r of rows){assert.ok(!seeds.has(r.seed));seeds.add(r.seed);}
  assert.equal(rows.length,state.openings);
  assert.deepEqual(compareRelay(v,model).overall,s.overall);
  const {base:a,learned:b}=s.overall;
  const underReserve=x=>x.rounds.filter(r=>r.leftSec<(r.r>=14?26:12)).length;
  const delta=(fn)=>sum(v,r=>fn(r.out.learned)-fn(r.out.base));
  const counter={i,mode:plan.mode,train:s.train,reused:s.reusedTrain??0,valid:v.length,
    examples:model.training.rows,games:s.games,base:a,learned:b,
    sustained:sum(v,r=>sustained(r.out.learned)),sustainedBoth:sum(v,r=>sustained(r.out.learned)&&r.out.learned.both),
    avgLayerDelta:delta(x=>x.target)/v.length,decisionsDelta:delta(x=>x.decisions),pass:s.pass,
    ...(joint?{baseUnder:sum(v,r=>underReserve(r.out.base)),under:sum(v,r=>underReserve(r.out.learned)),
      rounds:sum(v,r=>r.out.learned.rounds.length),lostSeat:sum(v,r=>r.out.base.alive&&!r.out.learned.alive),
      clockEnds:sum(v,r=>r.out.learned.cutoffs),maps:[...new Set(v.map(r=>r.out.base.opening.stage))].sort(),
      m06:sum(v,r=>r.out.base.opening.stage==='act3autochess_m06')}:{}),
  };
  all.push(counter);
  if(joint)for(const r of v){
    const {base,learned}=r.out;
    for(const c of chains(learned)){
      const initial=learned.changes.find(e=>e.r===c.r&&e.uid===c.uid&&e.kind==='clear');
      const before=x=>x.rounds.find(t=>t.r===c.r-1)?.target;
      const after=x=>x.rounds.find(t=>t.r===c.r+2)?.target;
      const gain=x=>Number.isFinite(before(x))&&Number.isFinite(after(x))?after(x)-before(x):null;
      const a=gain(base),b=gain(learned);
      examples.push({i,file:'../'+sub+'rows/'+r.file,style:r.id,...c,old:initial.old,
        baselineWindow:a,learnedWindow:b,windowDelta:a===null||b===null?null:b-a,
        left:initial.leftSec,oldTarget:base.target,target:learned.target,
        baseBoth:base.both,both:learned.both,win:learned.win});
    }
  }
}
const frames=read('joint-speed/perception-packaged.json'),checks=read('joint-speed/client.json');
const layout=read('joint-speed/layout-packaged.json').rounds;
const binary=new URL('../../dist/ArkAuto-Joint-win-x64.exe',root);
assert.equal(createHash('sha256').update(readFileSync(binary)).digest('hex'),frames.sha256.toLowerCase());
assert.ok(checks.ok&&frames.extractionVerified);
const overall={openings:seeds.size,games:sum(all,r=>r.games),train:sum(all,r=>r.train-r.reused),
  holdout:sum(all,r=>r.valid),joint:sum(all.slice(2),r=>r.train-r.reused+r.valid),
  jointValid:sum(all.slice(2),r=>r.valid),deployed:false,rows:all,examples};
save('relay.json',JSON.stringify(overall,null,2));
const secs=ms=>(ms/1000).toFixed(2);
const last=all.at(-1),joint=all.slice(2);
const completed=examples.filter(c=>c.i===last.i&&c.sustained);
const accepted=all.filter(r=>r.pass);
const lines=['# 连续换人与多人倒计时验收','',
  '最后一批在相同开局下新增 '+(last.learned.both-last.base.both+last.learned.bothLoss)+' 次双通，也丢掉了基线已有的 '+last.learned.bothLoss+' 次双通。'+completed.length+' 局完成了腾位、上场、跨回合保留与连续增长，其中 '+completed.filter(c=>c.target>c.oldTarget).length+' 局的终局目标层数高于基线。下一轮应将换人后相对原阵容的净增层数纳入训练，并检查换下干员对战斗和经济的影响。','',
  '本次使用网页引擎完成 '+overall.openings+' 个不同开局，包含 '+overall.train+' 个训练开局和 '+overall.holdout+' 个独立验收开局。四席终极模拟占 '+overall.joint+' 个开局，其中 '+overall.jointValid+' 个用于验收。实际跑了 '+overall.games+' 条对局轨迹。每个开局内共用相同初始条件，策略没有改变决策时，四人实验复用同一轨迹。','',
  '## 训练结果','',
  '| 批次 | 模式 | 训练开局 | 有干预的训练样本 | 验收开局 | 主线 基线→新策略 | 双通 基线→新策略 | 新策略最高目标层数 | 目标超过500且双通 |',
  '|---|---|---:|---:|---:|---:|---:|---:|---:|',
  ...all.map(r=>'| ['+r.i+'](../relay-'+r.i+'/summary.json) | '+(r.i>2?'四席终极':'独立 N20')+' | '+r.train+(r.reused?' 复用':'')+' | '+r.examples+' | '+r.valid+' | '+r.base.win+'→'+r.learned.win+' | '+r.base.both+'→'+r.learned.both+' | '+r.learned.max+' | '+r.learned.targetHigh+' |'),'',
  '第 1 批允许反复干预。第 2 批起，每局最多安排一次核心部署，总共最多改动四步。第 3 批启用四席和估算倒计时。第 4 批开始给同一干员连续留场且两次增层的行为加分。第 5 批只合并第 3、4 批的训练开局，重新拟合后用独立开局验收。各批种子不同，横向比较限于同一行内的成对成绩。','',
  '每批用 8 个采样线程，CUDA 辅助经济推理和 32 个小网络的联合训练，各训练 150 步。网络学习是否采纳整段操作，底模 AlphaArk 0.3.0 权重冻结。网页训练使用引擎布阵，桌面版使用 ONNX。四席中其余三席使用网页内置策略。对局开始前按指挥官、可入池核心与可用盟约筛选，未覆盖所有禁用组合。','',
  '## 同一名核心的留场情况','',
  '| 批次 | 有改动 | 腾位后立即上场 | 留至当轮末 | 留至下轮末 | 下轮有增长 | 连续两轮增长 | 连续增长且双通 |',
  '|---|---:|---:|---:|---:|---:|---:|---:|',
  ...all.map(({i,learned:b,sustained:n,sustainedBoth:y})=>'| '+[i,b.changed,b.paired,b.stayed,b.carried,b.growing,n,y].join(' | ')+' |'),'',
  '计数单位是验收开局。满场时先将非核心干员移回手牌，下一步从更新后的合法候选里核实预定干员的唯一编号。已有空位直接上场的局不计入腾位。持续增长要求同一张牌在三个连续整备结束时都在场，目标盟约持续激活且两次严格增加。该指标只能说明同时发生。层数可能来自其他干员或道具。','',
  '高层按单个目标盟约严格超过 500 层，低层为不足 200 层，四合院终点要求终局成型、目标 999 层且主线与隐藏战均通过。四席主线、双通均为队伍成绩，本席存活另计。','',
  '### 四席模拟中满足连续增长的全部换人案例','',
  '净增对照从换人前一轮末算到换人后第二轮末，按两条轨迹各自的增量相减。任一方提前淘汰导致记录不全时不推算。','',
  '| 批次 | 换人回合 | 换下 → 上场 | 原阵容增层 | 新策略增层 | 相对变化 |',
  '|---|---:|---|---:|---:|---:|',
  ...examples.filter(c=>c.sustained).map(c=>'| '+[c.i,c.r,c.old+' → '+c.name,c.baselineWindow??'—',c.learnedWindow??'—',c.windowDelta??'—'].join(' | ')+' |'),'',
  ...examples.filter(c=>c.sustained).map(c=>'- [第 '+c.i+' 批第 '+c.r+' 回合]('+c.file+')，'+c.old+'下场，'+c.name+'上场。目标层数 '+c.path.join(' → ')+'。终局由基线的 '+c.oldTarget+' 层变为 '+c.target+' 层，'+(c.both?'双通':c.win?'通过主线，未双通':'未过主线')+'。'),'',
  '## 多人时限','',
  '网页模拟从各轮配置时长中预扣初次识别中位数 11.823 秒，再扣行动成本。两步换人至少预留 7 秒，普通回合和首领回合分别另留 12 和 26 秒。必领奖励、尚未部署或没有合法结束动作时仍可能动用预留时间。以下为模型估算，并非实机超时次数。','',
  '| 批次 | 验收地图数 | 其中 M06 开局 | 提前收尾次数 | 低于预留时间的整备回合 | 基线存活而新策略离场的开局 |',
  '|---|---:|---:|---:|---:|---:|',
  ...joint.map(r=>'| '+[r.i,r.maps.length,r.m06,r.clockEnds,r.under+' / '+r.rounds,r.lostSeat].join(' | ')+' |'),'',
  '### M06 历史截图与调阵回放','',
  '回放使用同一场 PC 四人对局的 6 段记录。105 条状态、2,918 个候选用于诊断和估算，其中 96 次整备、68 次满场。没有最终结算，未作为胜负标签。','',
  '| 回合 | 历史步数 | 假定剩 60 秒 | 假定剩 36 秒 | 历史实测耗时 | 假定剩 60 秒的估计耗时 |',
  '|---|---:|---:|---:|---:|---:|',
  ...layout.map(r=>'| '+[r.round,r.assuming60s.fullSteps,r.assuming60s.selectedSteps,r.assuming36s.selectedSteps,secs(r.measuredLayoutMs)+' 秒',secs(r.assuming60s.projectedLayoutMs)+' 秒'].join(' | ')+' |'),'',
  '历史共 '+sum(layout,r=>r.assuming60s.fullSteps)+' 步，预估可缩至 '+sum(layout,r=>r.assuming60s.selectedSteps)+' 步。耗时从 '+secs(sum(layout,r=>r.measuredLayoutMs))+' 秒估至 '+secs(sum(layout,r=>r.assuming60s.projectedLayoutMs))+' 秒。估算沿用相同动作的历史耗时并计入首步开销，不含额外评分和预检。历史缺少每次调阵入口的实际剩余时间。首领战不启用缩短阵型。','',
  '原始回执间隔中位数 4.14 秒，P95 为 13.49 秒。当前没有新版的实机间隔或胜率。正常回合时间充足时仅采用模型评分不低于整套调阵的短方案，时间不足时要求保留至少 95% 的预测改善。未知倒计时会抑制额外操作，已部署且允许就绪时优先就绪。','',
  '第 9 回合失败图通过名称识别读出了三张招募奖励。实机仍需两帧一致及原提交校验。10 张历史单人商店图有 4 张可复用同帧已核实的手牌，6 张完整回退。六格装备商店仅记录识别结果，现有三格提交流程不能代点。未确认的装备槽和手牌仍可能导致停止。','',
  '方向框缺失、能证明尚未点击的购买失败可在同回合有限复核。每种错误每回合最多一次，不重放输入。失焦、主动停止、出现不明弹窗或无法核对局面时不继续。','',
  '## 发布状态','',
  (accepted.length?'通过离线训练门槛的批次为 '+accepted.map(r=>r.i).join('、'):'五批专项权重均未通过验收')+'。最后一批目标盟约平均层数相对基线变化 '+last.avgLayerDelta.toFixed(2)+' 层。验收要求已有主线、双通、成型及高层战果不丢失，并提升指定成型或高层战果。独立测试版仅打包客户端计时、识别和恢复改动，沿用原底模，未写入专项权重。没有启动官方客户端、模拟器或匹配。','',
  '[测试版 EXE](../../../dist/ArkAuto-Joint-win-x64.exe) · [打包验收](client.json) · [实机旧记录统计](summary.json) · [回放](layout-packaged.json) · [训练数据汇总](relay.json)','',
  '在项目目录运行 node tools/relay-report.mjs 可以从存档重新生成本报告。使用 node --test tests/relay.test.mjs 校验种子、合法候选、动作顺序与评分。'];
save('report.md',lines.join('\n'));
console.log(JSON.stringify({openings:overall.openings,games:overall.games,joint:overall.joint,valid:overall.jointValid}));
