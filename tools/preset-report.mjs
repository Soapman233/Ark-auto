// Reads only finished runs. Invoke after preset-coverage and preset-train.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';

const replica=process.argv[2]??'0';
assert.match(replica,/^[0-9]$/);
const root=new URL('../',import.meta.url);
const dir=new URL('runs/desktop-lab/presets/fit-'+replica+'/',root);
const read=(p,base=dir)=>JSON.parse(readFileSync(new URL(p,base),'utf8'));
const stat=read('status.json'),data=read('summary.json'),train=read('training.json'),model=read('gate.json');
assert.equal(stat.phase,'done');
const coverage=read('runs/desktop-lab/preset-coverage.json',root);
const styles=read('client/data/styles.json',root),pool=read('client/data/pool.json',root);
for(const f of ['styles','pool']){
  const key='data/'+f+'.json';
  assert.equal(coverage.sha256[key],createHash('sha256').update(readFileSync(new URL('client/'+key,root))).digest('hex'));
}
assert.equal(data.source['client/data/styles.json'],coverage.sha256['data/styles.json']);
assert.equal(data.version,coverage.version);
const lines=[],line=s=>lines.push(s??'');
const row=fields=>line('| '+fields.join(' | ')+' |');
function head(...cols){row(cols);row(cols.map(()=> '---'));}
const names={raw:'通用经济模型',desktop:'现有同价改购',learned:'补训后按局面决定是否介入'};
const {raw,desktop,learned,lost,gained}=data.overall;
const n=desktop.n,changed=learned.guided;
line('# 卫戍助手阵容预选对照');
line();
line('**本轮为离线诊断，未更新客户端。** 同一批 '+n+' 个独立开局，启用同价改购后有 '+desktop.formedBoth+' 局在最后一次整备仍符合预选并双通。补训后为 '+learned.formedBoth+' 局。补训策略在 '+changed+' 局额外介入，相对同价改购新增 '+gained+' 局双通，同时失去 '+lost+' 局原有双通。');
line();
line('## 同开局对照');
line();
head('策略','主线','双通','任一盟约高层双通','指定盟约高层双通','曾成型','终局成型双通','终局成型且指定高层双通');
for(const [k,s] of Object.entries({raw,desktop,learned}))row([names[k],s.main,s.both,s.high,s.targetHigh,s.formed,s.formedBoth,s.success]);
line();
line('双通要求主线和隐藏战均通过。高层要求终局单一生效盟约严格超过 500 层，低层为 0–199 层。指定盟约按每项预选的主目标统计，终局成型看最后一次整备。仅见过核心、仅买入手牌或由其他盟约叠高，均不能替代对应的达标条件。远见按规则允许手牌计数。');
line();
line('## 每种预选各 '+data.valid+' 个新开局');
line();
line('下表的箭头从现有同价改购指向补训候选。改购局数仅统计现有规则产生换购的开局。最高层取全部验证局中的目标盟约终局生效层数，包含失败局。');
line();
head('预选','目标','改购局数','额外介入','双通','曾成型','终局成型双通','目标高层双通','最高层');
for(const r of data.styles){
  const s=styles.find(x=>x.id===r.id);
  const pair=k=>r.desktop[k]+' → '+r.learned[k];
  row([r.name,pool.bonds[s.main],r.desktop.changed,r.learned.guided,pair('both'),pair('formed'),pair('formedBoth'),pair('targetHigh'),pair('max')]);
}
const court=data.styles.find(s=>s.id==='court'),assist=data.styles.find(s=>s.id==='assist');
line();
if(court)line('四合院保持规定站位、灵巧达到 999 层且双通的局数为 '+court.desktop.cap+' → '+court.learned.cap+'。');
if(assist)line('帕拉斯助力对局中，曾有两名精锐帕拉斯同时在场的局数为 '+assist.desktop.double+' → '+assist.learned.double+'。');
line();
line('## 预选限制与本轮成型判据');
line();
line('按 N20 选组后的 '+coverage.total.toLocaleString('en-US')+' 种禁用组合等权枚举。可选仅表示客户端没有因牌池阻止选择。全核心表示目录中的核心干员全部能进入自然牌池，不保证能抽齐、能激活所有副盟约或能按目标摆位。组合数不能当成实际概率。');
line();
head('流派','可选组合','可选且全核心可入池','单回合成型判据');
for(const r of data.styles){
  const c=coverage.rows.find(c=>c.id===r.id);
  row([r.name,c.selectable,c.unblockedAllCore,r.definition]);
}
line();
if(data.skipped.length)line('仅研究，未纳入本轮训练的项目有 '+data.skipped.join('、')+'。');
line();
line('## 训练与复核');
line();
line('- 读取客户端训练计划，单人 N20，使用预设推荐指挥官。只用开局公开信息筛选核心全入池、所需主盟约可用的局，不根据战果选局。每个流派等权，不能外推至随机局或多人模式。');
line('- 使用客户端同版 AlphaArk 0.3.0 经济权重和网页引擎布阵。模拟假设商店完全可见、状态同步，未启用动态转阵。没有复刻客户端的画面识别、操作延时、动作掩码和 ONNX 布阵，结果不能当作实机胜率。');
line('- 每项 '+data.train+' 个训练开局，先比较同价改购和直接执行专项策略。两组双通分别为 '+train.overall.desktop.both+' 和 '+train.overall.guided.both+'，分母为 '+train.overall.desktop.n+'。共有 '+model.examples+' 对出现不同选择，用当时可见的商店、血量、已有核心等信息拟合带 L2 正则的线性收益模型。');
line('- 验证前冻结参数。每局只在第一次出现不同建议时打分，正分才允许本局执行专项策略。按预选尝试补件、保留关键干员、上场、升本或调整四合院站位。成型判据来自预选说明，是本轮评估约定。一次满足判据不能证明持续有效供层。');
line('- 共计 '+stat.games+' 条完整运行轨迹。训练和验证使用独立种子，同一开局的对照组共享地图、首领、禁用和指挥官。保留逐局文件，任何结果都不会自动部署。');
line();
line('[完整统计](summary.json) · [训练对照](training.json) · [拟合参数](gate.json) · [运行配置](plan.json) · [牌池枚举](../../preset-coverage.json)');
writeFileSync(new URL('report.md',dir),lines.join('\n')+'\n','utf8');
console.log(new URL('report.md',dir).href);
