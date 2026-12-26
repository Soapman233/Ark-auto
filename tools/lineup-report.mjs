import assert from 'node:assert/strict';
import {existsSync,readFileSync,readdirSync,writeFileSync} from 'node:fs';
import {definitions} from '../lib/preset-formation.mjs';

const replica=process.argv[2]??'1';
assert.match(replica,/^[1-9]$/);
const dir=new URL('../runs/desktop-lab/lineup-'+replica+'/',import.meta.url);
const load=path=>JSON.parse(readFileSync(new URL(path,dir),'utf8'));
const cfg=load('plan.json'),result=load('results.json'),client=load('client.json'),status=load('status.json');
assert.ok(status.phase==='done'&&client.ok&&!client.deployed);
const catalog=load('../../../client/data/styles.json');
const names=Object.fromEntries(catalog.map(s=>[s.id,s.name]));
const rows=readdirSync(new URL('rows/',dir)).filter(f=>f.startsWith('test-')&&f.endsWith('.json'))
  .map(f=>load('rows/'+f));
const tag={build:'成型',hold:'留人',stack:'续层'};
const lines=[],line=(s='')=>lines.push(s);
const row=(...fields)=>line('| '+fields.join(' | ')+' |');
const head=(...fields)=>{row(...fields);row(...fields.map(()=> '---'));};
const pair=(o,k)=>o.base[k]+' → '+o.next[k];
const {base:a,next:b}=result.combo;
line('# 卫戍助手四阶段训练记录');
line();
line('**'+(result.selected.length?'通过单阶段筛选的有 '+result.selected.map(k=>tag[k]).join('、'):'本批没有通过单阶段筛选的新策略')+'。** 客户端继续使用原配置。下文将全部候选组合的离线结果单列，便于定位问题。');
line();
line('单人 N20，经济模型 AlphaArk 0.3.0，网页引擎布阵。共 '+result.completed+' 个不同开局，'+result.games+' 条实际模拟轨迹。每个开局固定指挥官、地图、禁用和首领。没有可执行干预的分支复用基线结果。');
line();
line('## 三项专项训练');
line();
line('每项使用同一批 '+cfg.train*cfg.ids.length+' 个训练开局，不重复计算开局总数。只有出现明确不同建议的开局才产生对应的训练样本。用显卡分别拟合三组两层神经网络。在另外 '+cfg.dev*cfg.ids.length+' 个开局上逐项筛选。箭头左侧为同价改购基线，右侧为候选。');
line();
head('阶段','训练样本','验证机会','介入局数','双通','终局成型双通','丢失原双通','新增双通','通过筛选');
for(const [key,label] of Object.entries(tag)){
  const s=load('stage-'+key+'.json');
  if(!s.examples){row(label,0,'—','—','—','—','—','—','无样本');continue;}
  row('['+label+'](stage-'+key+'.json)',s.examples,s.opportunities,s.next.changed,pair(s,'both'),pair(s,'formedBoth'),
    s.bothLoss,s.next.both-s.base.both+s.bothLoss,s.pass?'是':'否');
}
line();
line('筛选要求原有主线、双通、成型双通和高层双通逐局保留，并检查断阵、双精锐、有效样本与专项改善。总数增加仍可能有原来通关的开局退步。成型只看整备末是否满足组合，连续保持两轮也不能单独证明有持续供层。');
line();
line('## 独立验收');
line();
line('保留 '+a.n+' 个未参与拟合和筛选的新开局。三项候选在同一局内依次根据实际局面重新判断，每项最多介入一次，每回合至多一次。共 '+b.changed+' 局额外介入，'+result.combo.bothLoss+' 局失去原双通，另有 '+(b.both-a.both+result.combo.bothLoss)+' 局新增双通。');
line();
head('范围','开局','双通','曾成型','终局成型双通','连续至少两轮成型并双通','指定高层双通','阵容和高层均达标且双通');
for(const [label,o] of [['全部',result.combo],['核心全入池',result.complete.combo],['只要求主盟约可用',result.open.combo]]){
  row(label,o.base.n,...['both','formed','formedBoth','lasting','targetHigh','fullHigh'].map(k=>pair(o,k)));
}
line();
line('双通指主线与隐藏战均通过。高层指预选主盟约在终局激活且严格超过 500 层。未激活按 0 层计，低于 200 层的局数为 '+pair(result.combo,'low')+'。部分开放牌池仍可能恰好全员可用。两组均为分流派抽样，不代表实机随机胜率。');
line();
head('预选','额外介入','双通','终局成型双通','成型后终局失去','指定高层双通','指定盟约终局最高层');
for(const {id,combo:o} of result.byStyle)row(names[id],o.next.changed,...['both','formedBoth','lost','targetHigh','max'].map(k=>pair(o,k)));
line();
const group=id=>result.byStyle.find(s=>s.id===id).combo;
line('四合院站位达标、灵巧 999 且双通为 '+pair(group('court'),'cap')+' 局。助力预选中曾有双精锐帕拉斯同场为 '+pair(group('assist'),'double')+' 局。');
line();
line('## 四合院缺件定位');
line();
line('以下只看核心全入池的 '+(cfg.test-cfg.openSlots)+' 局。出现和获取统计进入经济决策候选的商店与奖励，不含开局自选等其他来源。上场按整备末记录，撤卖按当局发生过该动作计。');
line();
head('干员','出现可选项','购入或选奖','曾在整备末上场','发生撤换或卖出');
const court=rows.filter(r=>r.id==='court'&&!r.openPool);
for(const name of catalog.find(s=>s.id==='court').core){
  const hits=fn=>[r=>r.out.base,r=>r.out[r.links.combo]].map(get=>court.filter(r=>fn(get(r))).length).join(' → ');
  row(name,hits(v=>v.seen.includes(name)),hits(v=>v.bought.includes(name)),hits(v=>v.rounds.some(u=>u.members.includes(name))),
    hits(v=>v.removed.some(u=>u[2]===name)));
}
line();
if(existsSync(new URL('court-review.json',dir))){
  const review=load('court-review.json'),mon=review.units.find(s=>s.name==='Mon3tr');
  assert.equal(review.matched,court.length);
  line('用 CPU 重放这 '+review.matched+' 局，整备记录、改选和结算均与原候选一致。Mon3tr 从手牌卖出 '+mon.handSales+' 次，其中 '+mon.full+' 次没有剩余部署名额，'+mon.fieldable+' 次有直接上场动作。');
  for(const {seed,original:a,trial:b} of review.rows.filter(r=>r.trial)){
    line();
    line('开局 '+seed+' 第 '+b.action.r+' 回合尝试将第一次可替换的出售改为上场，保留本轮不回购限制。Mon3tr 在整备结束时在场的次数为 '+a.mon.length+' → '+b.mon.length+'，灵巧终局层数为 '+a.target+' → '+b.target+'，四合院成型回合为 '+a.formed+' → '+b.formed+'。');
  }
  line();
  line('[诊断记录](court-review.json)只用于定位瓶颈，不计入独立验收。后续可在不拆关键盟约的前提下，对照先腾位、再上场、跨回合留人的组合动作。');
  line();
}
line('## 第四阶段的客户端检查');
line();
const c=client.checks;
line('核对 '+Object.keys(c.package.sha256).length+' 个发布文件，原生推荐器通过 '+c.native.scenarios+' 个场景、'+c.native.results+' 条结果比对。'+c.purchase.tests+' 组改购与转阵测试、历史整备画面识别和历史商店推理通过。候选有 '+c.shadow.probes+' 个评分样本由客户端自带 Python 独立复算，最大绝对差为 '+c.shadow.maxError.toExponential(2)+'。');
line();
line('已排除客户端不支持的 link 和 skipOffer 专项建议。网页和客户端仍有候选动作与模型输入处理差异，网页引擎布阵也与客户端 ONNX 布阵不同。客户端实际加载的是原经济模型。新权重只在独立脚本中验算，未操作游戏、发送购买指令或替换 EXE。');
line();
line('## 各流派成型判据');
line();
for(const id of cfg.ids)line('- **'+names[id]+'**　'+definitions[id]+'。');
line();
line('[运行配置](plan.json) · [完整统计](results.json) · [客户端检查](client.json) · [训练程序](../../../tools/lineup-train.mjs)');
writeFileSync(new URL('report.md',dir),lines.join('\n')+'\n','utf8');
console.log(new URL('report.md',dir).href);
