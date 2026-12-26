// Build a single offline page from the four matched policy summaries only.
import assert from 'node:assert/strict';
import {existsSync,readFileSync,writeFileSync} from 'node:fs';
import {stackGoal} from '../web/bond-levels.js';

const root=new URL('../runs/bond-training/court-05/',import.meta.url);
const names={train:'历史训练',valid:'历史选型',consecutive:'连续开局测试',eligible:'四人同池测试'};
const routes=['基线','上轮','本轮'];
const fields=['主线','双通','高层通关','最高盟约','最高层','高层种数','灵巧层数','银灰有效回合','身后灵巧实加','总层'];
const header=['种子','首次机会','收牌分','收牌','撤回升本分','撤回升本','续阵分','续阵','首领放阵',
  ...routes.flatMap(k=>fields.map(f=>k+f))];

// Text fields are always quoted by silver-fifth. Allow commas, doubled quotes
// and line breaks only within such fields. Numeric fields are unquoted.
function csv(text){
  const field=/(?:"((?:[^"]|"")*)"|([^",\r\n]*))(,|\r?\n|$)/y;
  const rows=[];
  let row=[],i=text.charCodeAt(0)===0xfeff?1:0;
  while(i<text.length){
    field.lastIndex=i;
    const m=field.exec(text);
    assert.ok(m&&field.lastIndex>i,'CSV 格式错误，位置 '+i);
    const [,quoted,raw,sep]=m;
    if(!rows.length||[12,22,32].includes(row.length)){
      assert.notEqual(quoted,undefined,'文本列缺少双引号');
      row.push(quoted.replaceAll('""','"'));
    }else if(raw===''){
      assert.ok([1,2,4,6].includes(row.length),'数值缺失');
      row.push(null);
    }else{
      assert.match(raw,/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i);
      assert.ok(Number.isFinite(Number(raw)));
      row.push(Number(raw));
    }
    if(sep!==','){
      assert.equal(row.length,header.length,'CSV 列数不符');
      rows.push(row);row=[];
    }
    i=field.lastIndex;
  }
  assert.equal(row.length,0,'末行不完整');
  assert.deepEqual(rows.shift(),header);
  return rows;
}

const groups={},seen=new Set();
for(const id of Object.keys(names)){
  const file=new URL(id+'.csv',root),meta=new URL(id+'.json',root);
  if(!existsSync(file)||!existsSync(meta))continue;
  const rows=csv(readFileSync(file,'utf8'));
  const s=JSON.parse(readFileSync(meta,'utf8'));
  assert.deepEqual(rows.map(r=>r[0]),s.seeds);
  for(const r of rows){
    assert.ok(Number.isSafeInteger(r[0])&&!seen.has(r[0]),'种子重复或无效');
    seen.add(r[0]);
    for(const col of [3,5,7,8,9,10,11,19,20,21,29,30,31])assert.ok([0,1].includes(r[col]));
  }
  const sum=i=>rows.reduce((n,r)=>n+r[i],0);
  assert.deepEqual([sum(3),sum(5),sum(7),sum(8)],[s.collect,s.delays,s.build,s.release]);
  for(const [i,key] of ['base','previous','chosen'].entries()){
    const j=9+10*i,g=s[key];
    assert.deepEqual([rows.length,sum(j),sum(j+1),sum(j+2),rows.filter(r=>r[j+7]>0).length],
      [g.games,g.wins,g.hidden,g.high,g.effective]);
  }
  groups[id]={rows,policy:s.policy,diagnosticOnly:s.diagnosticOnly};
}
assert.ok(seen.size,'暂无完整评估数据');

function render({groups,names,routes,goal}){
  const $=id=>document.getElementById(id);
  const button=(label,fn,on=false)=>{
    const b=document.createElement('button');
    b.textContent=label;b.onclick=fn;b.setAttribute('aria-pressed',on);return b;
  };
  const filters={'全部开局':()=>true,'有效银灰四合院':r=>r[36],'有效成型且灵巧高层双通':r=>r[30]&&r[36]&&r[35]>goal.highAbove,
    '有效成型且灵巧满层双通':r=>r[30]&&r[36]&&r[35]===goal.cap,'收牌':r=>r[3],'撤回升本':r=>r[5],
    '续阵':r=>r[7],'首领拆阵':r=>r[8],'较基线新增高层通关':r=>r[31]>r[11],'较基线丢失高层通关':r=>r[31]<r[11],
    '较上轮新增高层通关':r=>r[31]>r[21],'较上轮丢失高层通关':r=>r[31]<r[21],
    '较基线新增双通':r=>r[30]>r[10],'较基线丢失双通':r=>r[30]<r[10]};
  const tier=n=>n===goal.cap?'满':n>goal.highAbove?'高':n<goal.lowBelow?'低':'中';
  const bar=n=>'<span data-tier="'+tier(n)+'" style="--w:'+n/goal.cap*100+'%">'+n+' · '+tier(n)+'</span>';
  const score=n=>n===null?'—':n.toFixed(3);
  const safe=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const table=(cols,body)=>'<table><thead><tr>'+cols.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+
    body.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
  let id,rows,index;
  function inspect(i){
    $('detail').hidden=!rows.length;$('empty').hidden=!!rows.length;
    if(!rows.length)return;
    index=(i+rows.length)%rows.length;
    const r=rows[index];
    $('seed').value=r[0];
    $('current').textContent=names[id]+' · '+r[0]+'　'+(index+1)+' / '+rows.length;
    $('decision').textContent=[r[1]?'首次机会在第 '+r[1]+' 回合':'无收牌机会',
      '收牌分 '+score(r[2]),'撤回升本分 '+score(r[4]),'续阵分 '+score(r[6])].join('　');
    const actions=['收牌','撤回升本','续阵','首领拆阵'].filter((_,j)=>r[[3,5,7,8][j]]);
    $('actions').textContent=actions.join(' → ')||'沿用基线';
    $('single').innerHTML=table(['路线','灵巧','最高盟约','最高层','高层种数','主线','双通','有效回合','身后实加','总层'],routes.map((label,i)=>{
      const [win,both,,name,peak,high,skill,valid,rear,total]=r.slice(9+10*i);
      return [label,bar(skill),safe(name)||'—',bar(peak),high,win?'通过':'未过',both?'是':'否',valid,rear,total];
    }));
  }
  function update(seed){
    const g=groups[id],match=filters[$('filter').value];
    rows=g.rows.filter(r=>match(r)&&String(r[0]).includes($('find').value.trim()));
    $('seed').replaceChildren(...rows.map(r=>new Option(r[0],r[0])));
    $('hit').textContent='筛选结果　'+rows.length+' / '+g.rows.length+' 局';
    $('flow').textContent=['收牌','撤回升本','续阵','首领拆阵'].map((name,i)=>name+' '+rows.filter(r=>r[[3,5,7,8][i]]).length+' 局').join('　');
    $('summary').innerHTML=table(['路线','主线','双通','高层通关','有效成型','成型双通','成型灵巧高层双通','成型灵巧满层双通'],routes.map((label,i)=>{
      const j=9+10*i,n=f=>rows.filter(f).length,valid=r=>r[j+7]&&r[j+1];
      return [label,n(r=>r[j]),n(r=>r[j+1]),n(r=>r[j+2]),n(r=>r[j+7]),n(valid),
        n(r=>valid(r)&&r[j+6]>goal.highAbove),n(r=>valid(r)&&r[j+6]===goal.cap)];
    }));
    inspect(Math.max(0,rows.findIndex(r=>r[0]===seed)));
  }
  function open(key,seed){
    id=key;
    const g=groups[id];
    $('tabs').replaceChildren(...Object.keys(groups).map(k=>button(names[k]+' · '+groups[k].rows.length,()=>open(k),k===id)));
    $('scope').textContent=({train:'历史训练组，已参与拟合。',valid:'历史选型组，已用于选择阈值。',
      consecutive:'独立测试，保留所有连续开局。',eligible:'独立条件测试，仅含四人均可入池的开局，不能外推到随机开局。'})[id]+(g.diagnosticOnly?' 仅供诊断。':'');
    $('filter').selectedIndex=0;$('find').value='';
    update(seed??g.rows.find(r=>r[36])?.[0]??g.rows.find(r=>r[3])?.[0]);
  }
  for(const f of Object.keys(filters))$('filter').add(new Option(f,f));
  for(const n of [61335,76162,78561,80512,80595]){
    const key=Object.keys(groups).find(k=>groups[k].rows.some(r=>r[0]===n));
    if(key)$('examples').append(button(names[key]+' '+n,()=>open(key,n)));
  }
  $('filter').onchange=$('find').oninput=()=>update();
  $('seed').onchange=()=>inspect($('seed').selectedIndex);
  $('back').onclick=()=>inspect(index-1);$('next').onclick=()=>inspect(index+1);
  open(groups.consecutive?'consecutive':groups.eligible?'eligible':Object.keys(groups)[0]);
}

// Post-test cases stay outside all four policy summaries and filters.
function supportExample(){
  const file=new URL('support/82794-1.json',root);
  if(!existsSync(file)||!groups.eligible)return '';
  const {alternative:g,actions}=JSON.parse(readFileSync(file,'utf8'));
  const locked=groups.eligible.rows.find(r=>r[0]===82794);
  assert.ok(g.win&&g.hiddenCleared&&g.seed===82794&&locked);
  const rows=g.rounds.slice(9).map(r=>{
    const a=actions[r.round],t=g.gains[r.round];
    const setup=a.court.full&&a.court.behind==='凛御银灰'?'银灰四合院':'隐德来希、帕拉斯';
    const fields=[r.round,setup,r.before.bonds.灵巧,t.self.灵巧??0,t.rear.灵巧,r.bonds.灵巧,r.hp];
    return '<tr>'+fields.map(x=>'<td>'+(x??0)+'</td>').join('')+'</tr>';
  });
  return '<section><h2>测试后单局复盘　82794 · 灵巧 '+g.rounds.at(-1).bonds.灵巧+' 层双通</h2>'+
    '<p>本轮模型沿用基线，灵巧 '+locked[35]+' 层。下面的路线来自单局搜索，不计入上表。</p>'+
    '<div class="scroll"><table><thead><tr><th>回合</th><th>关键站位</th><th>开战灵巧</th><th>佩佩自身实加</th><th>佩佩身后实加</th><th>结算灵巧</th><th>生命</th></tr></thead><tbody>'+
    rows.join('')+'</tbody></table></div><p>第 14 回合解除四人阵型，保留隐德来希，并调整帕拉斯的位置与朝向。第 15 回合开战时灵巧已经超过 500 层。</p>'+
    '<small>佩佩的两列只统计战斗加层，结算还包括其他来源。相邻回合之间的整备收益单独计算。</small></section>';
}
const data=JSON.stringify({groups,names,routes,goal:stackGoal}).replaceAll('<','\\u003c');
writeFileSync(new URL('report.html',root),`<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>第五轮 · 四合院训练复盘</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1120px;background:#f5f5ef;color:#192e31;font:15px/1.6 system-ui,sans-serif;padding:3vw;font-variant-numeric:tabular-nums}
h1{margin:0 0 14px;font-size:clamp(24px,4vw,36px)}h2{font-size:18px;margin:0}p{margin:8px 0;color:#496064}#scope{color:#98451e;font-weight:650}
nav,.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}section{background:white;border:1px solid #d7dfdb;border-radius:12px;padding:16px;margin:16px 0}
button,input,select{border:1px solid #bdcdcc;color:inherit;background:white;border-radius:6px;font:inherit;padding:5px 10px;max-width:100%}input{width:10em}
button,select{cursor:pointer}button:hover{border-color:#00796c}button[aria-pressed=true]{background:#155247;color:white}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right}th,td{padding:8px 10px;border-bottom:1px solid #e8eeec}
th{color:#597071;font-weight:500;font-size:13px}tr>:first-child{text-align:left}tbody tr:last-child{background:#eaf6f1;color:#13594d;font-weight:700}
[data-tier]{display:block;min-width:96px;padding:2px 6px;background:linear-gradient(90deg,var(--c,#e4e9eb) var(--w),transparent var(--w))}
[data-tier=中]{--c:#d4e5f6}[data-tier=高]{--c:#a3e2cd}[data-tier=满]{--c:#ffdd8b}small{color:#526669}#current{margin-right:auto}

#actions{font-weight:700;color:#155247}#flow{font-size:14px}
</style><body><small>卫戍协议　/　单人规程 20　/　复奏</small><h1>第五轮 · 四合院训练复盘</h1>
<nav id="tabs"></nav><p id="scope"></p>
<section><div class="row"><h2 id="hit" aria-live="polite"></h2><select id="filter" aria-label="筛选条件"></select>
<input id="find" type="search" inputmode="numeric" placeholder="搜索组内种子" aria-label="搜索组内种子"></div>
<p id="flow"></p><div id="summary" class="scroll"></div><small>上表为筛选后的局数。高层通关要求主线通过且至少一项盟约超过 500 层。有效成型只计银灰位于佩佩身后且同轮身后实加灵巧的完整四合院。</small></section>
<div class="row" id="examples">历史案例</div><p id="empty" hidden>没有符合条件的开局。请清空搜索或更换筛选条件。</p>
<section id="detail"><div class="row"><h2 id="current"></h2><button id="back">上一局</button><select id="seed" aria-label="选择开局"></select><button id="next">下一局</button></div>
<p id="actions"></p><p id="decision"></p><div class="scroll" id="single"></div>
<small>单盟约 0–199 为低层，200–500 为中层，501–999 为高层，999 同时计满层。灵巧为 0 时也可能未激活。双通要求主线和隐藏均通过。</small></section>
<p>基线沿用升本与留牌策略，上轮为第四轮两阶段模型。短横线表示没有评分，实际选择还取决于持牌、生命和当前层数。</p>
<details><summary>如何看懂升本和站位选择</summary>
<p>“撤回升本”表示取消本次四合院策略强加的升本，之后的经济与站位由原模型接手。已经花掉的金币和损失的生命照常保留。</p>
<p>以历史训练局 80595 为例，第 9 回合还没拿到佩佩，生命只剩 12 点。原打法会用光 11 金升五本。本轮保留经济模型的购买选择，最后通过主线和隐藏。</p>
<p>银灰四合院曾成型、首领回合仍为四本、生命至少 9 点且灵巧在 350–749 层时，才会放弃维持四合院。佩佩只能移到合法空格或原地调整朝向。</p></details>
${supportExample()}
<script>(${render.toString()})(${data})</script></body></html>`);
console.log('已生成第五轮复盘',Object.keys(groups),seen.size);
