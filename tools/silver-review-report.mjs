// Offline, read only completed CSV / summary pairs. Keep the final page portable.
import assert from 'node:assert/strict';
import {existsSync,readFileSync,writeFileSync} from 'node:fs';
import {stackGoal} from '../web/bond-levels.js';

const root=new URL('../runs/bond-training/court-04/',import.meta.url);
const names={train:'历史训练',valid:'历史选型',consecutive:'连续开局测试',eligible:'四人入池测试'};
const routes=['基线','上一轮','收牌后停止','收牌后继续','本轮'];
const fields=['主线','双通','高层通关','最高层','高层种数','灵巧','银灰有效回合','身后灵巧实加','总层'];
const header=['种子','首次机会','收牌评分','收牌','可复核','续阵评分','继续追阵',...routes.flatMap(r=>fields.map(f=>r+f))];
const groups={},seen=new Set();
for(const id of Object.keys(names)){
  const csv=new URL(id+'.csv',root),json=new URL(id+'.json',root);
  if(!existsSync(csv)||!existsSync(json))continue;
  const [first,...lines]=readFileSync(csv,'utf8').trim().split(/\r?\n/);
  assert.equal(first,header.join(','));
  const {policy,diagnosticOnly,seeds,result,collect,reviews,build}=JSON.parse(readFileSync(json,'utf8'));
  const rows=lines.map(line=>{
    const row=line.split(',').map(v=>v===''?null:Number(v));
    assert.equal(row.length,header.length);
    assert.ok(row.every((v,i)=>v===null?[1,2,5].includes(i):Number.isFinite(v)));
    assert.ok(!seen.has(row[0]),'开局重复');
    seen.add(row[0]);
    return row;
  });
  assert.deepEqual(rows.map(r=>r[0]),seeds);
  const sum=i=>rows.reduce((s,r)=>s+r[i],0);
  assert.deepEqual([sum(3),sum(4),sum(6)],[collect,reviews,build]);
  for(const [i,key] of ['control','old','collectOnly','continueAll','chosen'].entries()){
    const s=result[key],j=7+i*fields.length;
    assert.deepEqual([rows.length,sum(j),sum(j+1),sum(j+2)],[s.games,s.wins,s.hidden,s.high]);
  }
  groups[id]={policy,diagnosticOnly,rows,collect,reviews,build};
}
assert.ok(seen.size,'未找到完整评估记录');

function render({groups,names,routes,goal}){
  const $=id=>document.getElementById(id);
  const button=(text,fn,active=false)=>{
    const b=document.createElement('button');
    b.textContent=text;b.onclick=fn;b.setAttribute('aria-pressed',active);return b;
  };
  const filters={'全部开局':()=>true,'本轮收牌':r=>r[3],'本轮续阵':r=>r[6],'有效四合院':r=>r[49],
    '灵巧高层双通':r=>r[44]&&r[48]>goal.highAbove,'有效满层双通':r=>r[44]&&r[49]&&r[48]===goal.cap,
    '新增高层通关':r=>r[45]>r[9],'丢失高层通关':r=>r[45]<r[9],'新增双通':r=>r[44]>r[8],'丢失双通':r=>r[44]<r[8],
    '停止与继续有差异':r=>r.slice(25,34).some((v,i)=>v!==r[i+34])};
  const band=n=>n===goal.cap?'满':n>goal.highAbove?'高':n<goal.lowBelow?'低':'中';
  const score=n=>n===null?'—':n.toFixed(2);
  const bar=n=>`<span class="bar" data-tier="${band(n)}" style="--w:${100*n/goal.cap}%">${n} · ${band(n)}</span>`;
  const table=(titles,body)=>'<table><thead><tr>'+titles.map(t=>'<th>'+t+'</th>').join('')+'</tr></thead><tbody>'+
    body.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
  let id,rows,index;
  function inspect(i){
    if(!rows.length){$('detail').hidden=true;$('empty').hidden=false;return;}
    $('detail').hidden=false;$('empty').hidden=true;
    index=(i+rows.length)%rows.length;
    const row=rows[index],[seed,round,a,take,review,b,build]=row;
    $('seed').value=seed;
    $('current').textContent=names[id]+' · '+seed+'　'+(index+1)+' / '+rows.length;
    const policy=groups[id].policy;
    const opportunity=round>9?'第 10 回合才有机会，已过收牌窗口':round?'第 '+round+' 回合出现机会':'未出现机会';
    const picked=take?(a>policy.early?'按评分收牌':'按阵容条件收牌'):'沿用基线';
    const follow=build?(b>policy.late?'按评分续阵':'按阵容条件续阵'):'停止追阵';
    $('decision').textContent=opportunity+'　收牌评分 '+score(a)+'　'+picked+'　'+
      (review?'第 9 回合后复核　续阵评分 '+score(b)+'　'+follow:take?'未进入复核':'');
    $('single').innerHTML=table(['路线','灵巧','最高层','高层种数','主线','双通','有效回合','身后实加','总层'],routes.map((name,i)=>{
      const [win,both,,peak,high,skill,valid,rear,total]=row.slice(7+9*i);
      return [name,bar(skill),bar(peak),high,win?'通过':'未过',both?'是':'否',valid,rear,total];
    }));
  }
  function update(seed){
    const group=groups[id],match=filters[$('filter').value];
    rows=group.rows.filter(r=>match(r)&&String(r[0]).includes($('find').value.trim()));
    $('seed').replaceChildren(...rows.map(r=>new Option(r[0],r[0])));
    $('hit').textContent='筛选结果　'+rows.length+' / '+group.rows.length+' 局';
    $('summary').innerHTML=table(['路线','主线','双通','高层通关','有效成型','成型双通','成型灵巧高层双通','成型满层双通'],routes.map((name,i)=>{
      const j=7+9*i,n=f=>rows.filter(r=>f(r,j)).length;
      return [name,n(r=>r[j]),n(r=>r[j+1]),n(r=>r[j+2]),n(r=>r[j+6]),n(r=>r[j+6]&&r[j+1]),
        n(r=>r[j+6]&&r[j+1]&&r[j+5]>goal.highAbove),n(r=>r[j+6]&&r[j+1]&&r[j+5]===goal.cap)];
    }));
    inspect(Math.max(0,rows.findIndex(r=>r[0]===seed)));
  }
  function open(key,seed){
    id=key;
    const g=groups[key],p=g.policy;
    $('tabs').replaceChildren(...Object.keys(groups).map(k=>button(names[k]+' · '+groups[k].rows.length,()=>open(k),key===k)));
    $('scope').textContent=({train:'历史训练组，已参与拟合。',valid:'历史选型组，已用于选择阈值。',
      consecutive:'独立测试，保留所有连续开局。',eligible:'独立条件测试，仅含四人均可入池的开局，不能外推到随机开局。'})[key]+(g.diagnosticOnly?' 仅供诊断。':'');
    $('flow').textContent=`整组收牌 ${g.collect} 局　复核 ${g.reviews} 局　续阵 ${g.build} 局　｜　收牌阈值 ${p.early}　续阵阈值 ${p.late}`;
    $('filter').selectedIndex=0;$('find').value='';
    update(seed??g.rows.find(r=>r[49])?.[0]??g.rows.find(r=>r[3])?.[0]);
  }
  for(const f of Object.keys(filters))$('filter').add(new Option(f,f));
  for(const n of [61335,76162,78561]){
    const key=Object.keys(groups).find(k=>groups[k].rows.some(r=>r[0]===n));
    if(key)$('examples').append(button(names[key]+' '+n,()=>open(key,n)));
  }
  $('filter').onchange=$('find').oninput=()=>update();
  $('seed').onchange=()=>inspect($('seed').selectedIndex);
  $('back').onclick=()=>inspect(index-1);$('next').onclick=()=>inspect(index+1);
  open(groups.consecutive?'consecutive':groups.eligible?'eligible':Object.keys(groups)[0]);
}

const data=JSON.stringify({groups,names,routes,goal:stackGoal}).replaceAll('<','\\u003c');
const probeFile=new URL('boss-probe/80512-final-6.json',root);
function probeDetail(){
  if(!existsSync(probeFile))return '';
  const {alternative:g,actions}=JSON.parse(readFileSync(probeFile,'utf8'));
  const last=g.rounds.at(-1);
  assert.ok(g.win&&g.hiddenCleared&&g.seed===80512&&last.bonds.灵巧===505);
  const body=g.rounds.slice(10).map(r=>{
    const a=actions[r.round],gains=g.gains[r.round];
    const pos=a.field.find(([n])=>n==='佩佩');
    const facing={RIGHT:'右',LEFT:'左',UP:'上',DOWN:'下'}[pos[2]];
    return '<tr>'+[r.round,pos[1]+' 朝'+facing,a.court.full?'是':'否',a.court.behind,
      r.before.bonds.灵巧,gains.self.灵巧??0,gains.rear.灵巧??0,r.bonds.灵巧,r.hp]
      .map(v=>'<td>'+v+'</td>').join('')+'</tr>';
  }).join('');
  return '<section><h2>测试后单局复盘　80512 · 灵巧 505 层双通</h2>'+
    '<p>固定模型沿用基线，灵巧 236 层双通。下表是另行搜索得到的路线，不计入上面的模型成绩。第 11–13 回合保持银灰四合院，第 14、15 回合沿用原班输出，只调整佩佩。</p>'+
    '<div class="scroll"><table><thead><tr><th>回合</th><th>佩佩位置</th><th>成型</th><th>身后</th><th>开战灵巧</th><th>自身实加</th><th>身后实加</th><th>结算灵巧</th><th>生命</th></tr></thead><tbody>'+
    body+'</tbody></table></div><small>位置采用引擎行、列坐标。两列实加仅统计佩佩的战斗加层，其他来源已计入结算灵巧。</small></section>';
}
writeFileSync(new URL('report.html',root),`<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>四合院 · 两阶段转阵复盘</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1120px;background:#f5f5ef;color:#192e31;font:15px/1.6 system-ui,sans-serif;padding:3vw;font-variant-numeric:tabular-nums}
h1{margin:0 0 14px;font-size:clamp(24px,4vw,36px)}h2{font-size:18px;margin:0}p{margin:8px 0;color:#496064}#scope{color:#98451e;font-weight:650}
nav,.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}section{background:white;border:1px solid #d7dfdb;border-radius:12px;padding:16px;margin:16px 0}
button,input,select{border:1px solid #bdcdcc;color:inherit;background:white;border-radius:6px;font:inherit;padding:5px 10px;max-width:100%}input{width:10em}
button,select{cursor:pointer}button:hover{border-color:#00796c}button[aria-pressed=true]{background:#155247;color:white}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right}th,td{padding:8px 10px;border-bottom:1px solid #e8eeec}
th{color:#597071;font-weight:500;font-size:13px}tr>:first-child{text-align:left}tbody tr:last-child{background:#eaf6f1;color:#13594d;font-weight:700}
.bar{display:block;min-width:96px;padding:2px 6px;background:linear-gradient(90deg,var(--c,#e4e9eb) var(--w),transparent var(--w))}
[data-tier=中]{--c:#d4e5f6}[data-tier=高]{--c:#a3e2cd}[data-tier=满]{--c:#ffdd8b}small{color:#526669}#current{margin-right:auto}
</style><body><small>卫戍协议　/　单人规程 20　/　复奏</small><h1>四合院 · 两阶段转阵复盘</h1>
<nav id="tabs"></nav><p id="scope"></p><p id="flow"></p>
<section><div class="row"><h2 id="hit" aria-live="polite"></h2><select id="filter" aria-label="筛选条件"></select>
<input id="find" type="search" inputmode="numeric" placeholder="搜索组内种子" aria-label="搜索组内种子"></div>
<div id="summary" class="scroll"></div><small>表内为局数。高层通关需通过主线且任一盟约超过 500 层。成型统计仅计银灰在佩佩身后且同轮实加灵巧的完整四合院。</small></section>
<div class="row" id="examples">历史案例</div><p id="empty" hidden>没有符合条件的开局。请清空搜索或更换筛选条件。</p>
<section id="detail"><div class="row"><h2 id="current"></h2><button id="back">上一局</button><select id="seed" aria-label="选择开局"></select><button id="next">下一局</button></div>
<p id="decision"></p><div class="scroll" id="single"></div><small>单盟约按 0–199 低、200–500 中、501–999 高分档，999 为满层。灵巧列为 0 时也可能未激活。双通要求主线、隐藏均通过。</small></section>
<p>收牌后停止与继续只对本轮启用收牌的开局改变后续选择。两条分支都保留前九回合的结果。未收牌时均沿用基线。</p>
<details><summary>为什么有些评分低于阈值也会转阵？</summary>
<p>第 7–9 回合需已持有佩佩或至少 4 名精锐。满足这项条件后，如果灵巧已激活且并列或独占最高，并持有迷迭香或卡达，就算评分不高也会收牌。</p>
<p>第 10 回合行动前需生命至少 9 点、灵巧至少 55 层，已持有佩佩和另一名核心。若已到五本、生命至少 15 点、灵巧不低于其他盟约，且已有三名核心或灵巧至少 150 层，即可按阵容条件续阵。</p></details>
${probeDetail()}
<script>(${render.toString()})(${data})</script></body></html>`);
console.log('已生成复盘',Object.keys(groups),seen.size);
